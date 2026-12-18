[[05 — Idempotency и надёжная доставка|← Урок 5]] · [[00 — Оглавление|Оглавление]] · Следующий: [[07 — Ошибки, retry и observability]]

# Урок 6 — Durable Execution — что n8n умеет и чего нет

> [!summary] Коротко
> Durable execution — прогресс процесса живёт **вне памяти процесса** и восстанавливается после сбоя с того шага, где остановился ([[Durable Execution]]). n8n умеет **durable ожидание**: Wait на долгий срок (> ~65 с) выгружает execution в БД (`waitTill`) и потом продолжает его. Но n8n **не умеет durable исполнение**: нет checkpoint'а после каждой ноды и replay — если worker упал посреди execution, оно станет `crashed` или (в queue mode, как stalled job) начнётся **с начала**. Отсюда архитектура: шаги — идемпотентные, длинные процессы — разрезаны на короткие executions со состоянием в своей БД, а критичное ядро с деньгами/днями ожидания — в Temporal / Step Functions / Durable Functions.

## Цель

Точно знать границы durability n8n и уметь проектировать workflow, которые переживают рестарт, — или вовремя выбрать другой движок.

## Термины

- **Durable timer** — таймер, хранящийся в БД, а не в памяти.
- **Checkpoint** — сохранённое состояние после шага.
- **Event history + replay** — Temporal/Durable Functions: история решений, по которой координатор восстанавливается.
- **Stalled job** — Bull-задача, чей worker перестал продлевать lock; Bull ставит её обратно в очередь.
- **Crashed execution** — статус n8n для execution, прерванного падением процесса.
- **Save execution progress** — настройка workflow: сохранять данные после каждой ноды (для диагностики/ручного retry с ноды).

## Теория

### Что переживает рестарт в n8n

| Ситуация | Что происходит | Источник |
|---|---|---|
| Execution в `waiting` (Wait > ~65 с, Send and Wait, Form) | Хранится в БД с `waitTill`; после рестарта продолжается | docs + опыт сообщества |
| Wait < ~65 с | Держится **в памяти** процесса | docs ⚠️ |
| Schedule при падении инстанции | С 2.45.0 durable scheduler: «reaper» отдаёт запуск другой инстанции | docs.n8n.io/durable-scheduler |
| Worker упал посреди execution (queue mode) | Нет mid-workflow checkpoint; job может стать stalled и **перезапуститься с начала** или помечается crashed | community.n8n.io ⚠️ |
| Regular mode, процесс упал | Executions в полёте → crashed | community |
| Redis потерян посреди execution | Execution висит `running` до рестарта main → crashed, последний шаг неясен; *Save execution progress* помогает разобраться | community |
| Ручной retry | «Retry with original/current workflow» — с упавшей ноды (если есть данные) | UI |

> Важно: поведение queue mode при сбоях — **из обсуждений сообщества, не из гарантий в документации**, и менялось между 2.x версиями (были регрессии с Wait в 2.16.x). Для прода — проверяй chaos-тестом на своей версии.

### Сравнение с настоящими durable-движками

```mermaid
flowchart TB
    subgraph T[Temporal / Durable Functions]
      W1[Workflow code] -->|решение| H[(Event history)]
      H -->|replay после сбоя| W1
      W1 --> A1[Activity 1 ✓ записана]
      W1 --> A2[Activity 2 ⟳ повтор только её]
    end
    subgraph N[n8n]
      E[Execution] --> N1[Node 1 ✓]
      N1 --> N2[Node 2 💥 worker crash]
      N2 -. перезапуск .-> E
      E -. снова .-> N1
    end
```

| | n8n | Temporal | AWS Step Functions | Azure Durable Functions |
|---|---|---|---|---|
| Восстановление | С начала / crashed | С последнего шага (replay) | С последнего state | С последнего шага (replay) |
| Долгие ожидания | Wait (БД) | Durable timers, signals | Wait state, callback token (до 1 года, Standard) | Durable timers, external events |
| Retry политика | Per node (Retry On Fail) | Per activity, декларативно | Per state (Retry/Catch) | Per activity |
| Детерминизм кода | Не нужен | Обязателен | — (декларативно) | Обязателен для orchestrator |
| Версионирование «летящих» процессов | Executions доживают на старой версии? ⚠️ — проверяй | Явный versioning API | Версии state machine | Явный versioning |
| Порог входа | Часы | Недели | Дни | Дни (.NET) |

### Паттерны «durable поверх n8n»

1. **Короткие executions + состояние в своей БД.** Процесс «заявка → approval → исполнение → follow-up через 3 дня» = несколько workflow, каждый короткий; статус в таблице `requests(status, next_action_at)`. Schedule каждые 5 минут берёт «созревшие» записи. Это state machine в БД — надёжно, прозрачно, переживает всё.
2. **Идемпотентные шаги** (урок 5) — тогда «перезапуск с начала» безопасен, лишь дорог.
3. **Дорогие шаги кэшировать по ключу**: результат LLM-классификации записать в БД по `eventKey`; при перезапуске — взять из БД, не вызывать Claude снова.
4. **Делегировать ядро.** n8n принимает событие и вызывает .NET-сервис / Step Functions / Temporal workflow, получает колбэк. n8n — края, ядро — durable.
5. **Wait только для «человеческих» ожиданий** (approval, форма), не для «подождать 2 часа и повторить» — для этого Schedule + статус.

## Практика

1. **Chaos-тест durability.** Sub-workflow Create ticket: перед HTTP Request поставь Wait 2 минуты. Запусти execution, во время Wait сделай `docker compose restart n8n`. Продолжилось ли? Посмотри в Postgres: `SELECT id, status, "waitTill" FROM execution_entity ORDER BY id DESC LIMIT 5;` ⚠️ проверь имя таблицы/колонки.
2. Теперь Wait 20 секунд и рестарт во время него. Что случилось?
3. Поставь в TicketApi `delayMs=30000`, запусти execution и убей n8n посреди HTTP-вызова. Статус execution? Создан ли тикет? Что сделает ручной retry — и спасёт ли idempotency key?
4. Реализуй паттерн 1: таблица `triage_requests(event_key, status, classified_json, next_action_at)`; Intake только пишет `received`; отдельный workflow по Schedule обрабатывает `received` → `classified` → `ticket_created`. Убивай n8n в любой момент — проверь, что всё доезжает.

## Грабли

> [!warning] «Wait 3 дня» как бизнес-логика
> Тысячи executions в `waiting` в БД, привязанные к версии workflow на момент запуска; изменить логику «летящих» процессов сложно; отменить — вручную. Для длинных бизнес-таймеров — статус + `next_action_at` + Schedule.

> [!warning] Перезапуск с начала = повтор всех эффектов
> Если шаги не идемпотентны, «самовосстановление» queue mode — это дубли тикетов и писем. Сначала урок 5, потом queue mode.

> [!warning] Graceful shutdown
> Деплой/рестарт worker'а без ожидания завершения executions → crashed. Давай контейнеру время (`stop_grace_period` в compose, `terminationGracePeriodSeconds` в k8s) и следи за настройкой graceful shutdown timeout n8n ⚠️.

## 💡 Архитектор-угол

- Фраза для заказчика: **«n8n надёжно ждёт, но ненадёжно делает»**. Ожидание человека — ок. Многошаговая транзакция с деньгами — нет, если шаги не идемпотентны.
- Критерий перехода на durable-движок: процесс **длится дольше рабочего дня И** имеет **неидемпотентные/дорогие эффекты И** потеря/дубль стоит денег или репутации. Два «да» из трёх — уже повод для ADR.
- AWS-линия плана: Step Functions — естественный «durable-сосед» n8n на AWS; Azure — Durable Functions на .NET (тот же стек, что у тебя).

## Самопроверка

> [!question]- Что значит «n8n надёжно ждёт, но ненадёжно делает»?
> Долгие Wait/Send and Wait хранятся в БД и переживают рестарт, но исполнение нод не чекпоинтится: упавший execution перезапускается с начала или становится crashed.

> [!question]- Чем replay в Temporal отличается от перезапуска в n8n?
> Temporal восстанавливает workflow по истории, не повторяя завершённые activities; n8n повторяет весь execution, включая уже выполненные побочные эффекты.

> [!question]- Как сделать процесс «follow-up через 3 дня» без Wait на 3 дня?
> Хранить статус и `next_action_at` в таблице; Schedule-workflow регулярно выбирает созревшие записи и выполняет шаг идемпотентно.

> [!question]- Почему результат LLM стоит сохранять по ключу события?
> При перезапуске не платить повторно и не получить другой (недетерминированный) ответ, который поменяет ветку процесса.

## Задание

Опиши в ADR лабы раздел «Durability»: какие сбои ты проверил (рестарт в Wait, падение посреди HTTP, потеря Redis — в уроке 11), что наблюдал, какие паттерны применил, и при каких условиях процесс стоит переносить в Step Functions / Durable Functions.
