---
tags: [learning, rabbitmq, dotnet, iot, messaging]
created: 2026-06-14
project: IoT-телеметрия (ESP32 → RabbitMQ → .NET → PostgreSQL)
---

# RabbitMQ — основы и шпаргалка

> [!abstract] Контекст
> Заметка по проекту сбора телеметрии. Устройство публикует по MQTT,
> RabbitMQ (с плагином `rabbitmq_mqtt`) принимает, .NET consumer читает по AMQP
> и пишет в PostgreSQL.

## Путь сообщения

```mermaid
flowchart TD
    P["Publisher (ESP32)<br/><i>издатель</i>"] -->|"publish: routing key"| E["amq.topic<br/><i>вкладка Exchanges</i>"]
    E -->|"binding: sensors.#"| Q["telemetry.ingest<br/><i>вкладка Queues</i>"]
    Q -->|"доставка, ack"| C[".NET consumer<br/><i>Connections / Channels</i>"]
    C --> DB[("PostgreSQL")]
```

Главное правило: **издатель никогда не пишет в очередь напрямую.** Он бросает
сообщение в обменник (exchange), а тот по правилам (binding) раскладывает его
по очередям.

## Терминология (ядро)

| Понятие | Что это | Аналогия |
|---|---|---|
| **Connection** | TCP-соединение приложения с брокером. Долгоживущее, обычно одно на приложение. | Физический сокет / магистраль |
| **Channel** | Лёгкий виртуальный канал внутри Connection. Все операции идут через него. | Полоса на магистрали |
| **Exchange** | Маршрутизатор. Сам ничего не хранит, решает «куда». | Диспетчер / роутер |
| **Queue** | Буфер. Хранит сообщения, пока их не заберёт consumer. | Почтовый ящик |
| **Binding** | Правило связи «обменник → очередь» (напр. `sensors.#`). | Правило маршрутизации |
| **Routing key** | «Адрес» на сообщении. | Адрес на конверте |
| **ack** | Подтверждение «я обработал, можно удалять». | Уведомление о вручении |

### Жизненный цикл сообщения

`Ready` (лежит в очереди) → `Unacked` (выдано consumer'у, ждёт подтверждения)
→ **ack** → удалено.
Эти три счётчика (Ready / Unacked / Total) смотрим на вкладке **Queues**.

> [!tip] Диагностика по счётчикам
> - Ready растёт, Unacked = 0 → consumer не читает (упал / не подключился).
> - Unacked большой → consumer берёт, но не успевает обрабатывать.

## Типы обменников

| Тип | Маршрутизация |
|---|---|
| **direct** | Точное совпадение routing key с binding key |
| **fanout** | Копия во все привязанные очереди, ключ игнорируется |
| **topic** | Совпадение по шаблону: `*` = один уровень, `#` = любое число |
| **headers** | По заголовкам сообщения, а не по ключу |

> [!info] Почему в проекте именно topic
> 1. MQTT-плагин складывает сообщения в `amq.topic` (фиксированное поведение).
> 2. Нужны шаблоны: `sensors.#` ловит все устройства одной строкой.
>    В direct пришлось бы прописывать отдельный binding на каждое устройство.

## MQTT vs AMQP

| | MQTT | AMQP |
|---|---|---|
| Назначение | Лёгкий, для устройств | «Взрослый», для серверов |
| Порт | 1883 | 5672 |
| Модель | publish/subscribe по топикам | exchange / queue / binding / ack |
| Аналогия | SMS | Заказное письмо с уведомлением |

Плагин `rabbitmq_mqtt` переводит MQTT → AMQP: топик `sensors/livingroom/temperature`
(слеши) превращается в routing key `sensors.livingroom.temperature` (точки).

## Вкладки management UI (http://localhost:15672)

**Каждодневные:**
- **Overview** — общий дашборд, здоровье ноды, суммарные rate.
- **Queues and Streams** — самый полезный экран: Ready / Unacked / Total.
- **Connections** — кто подключён (API, устройства). Приложение = соединение.
- **Channels** — каналы внутри соединений, активность consumer'ов.
- **Exchanges** — обменники и их биндинги.

**Настроечные (редко):**
- **Admin → Users** — пользователи и права (здесь создать юзера `esp` для устройства).
- **Virtual Hosts** — логическая изоляция (dev / staging в одном брокере).

**Продвинутые (потом):**
- **Policies** — декларативные правила по шаблону имени (TTL, лимиты, DLX, репликация).
- **Limits** — лимиты ресурсов на vhost/пользователя.
- **Feature Flags / Deprecated Features** — переключатели при апгрейдах.
- **Cluster** — состав кластера из нескольких нод.

## Как работает consumer (`ExecuteAsync`)

> [!note] RabbitMQ.Client 7.x — полностью асинхронный API (`IChannel`, не `IModel`).

1. `CreateConnectionAsync` — открыть Connection.
2. `CreateChannelAsync` — открыть Channel (через него все операции).
3. `QueueDeclareAsync` — убедиться, что очередь существует (идемпотентно).
4. `QueueBindAsync` — правило: `amq.topic` + `sensors.#` → очередь.
5. `BasicQosAsync(prefetch: 50)` — flow control: не больше 50 неподтверждённых за раз.
6. `AsyncEventingBasicConsumer` + подписка на `ReceivedAsync`.
7. `BasicConsumeAsync(autoAck: false)` — слушать, подтверждать вручную.
8. На сообщение: parse → DI-scope → `DbContext` → запись → `BasicAckAsync`
   (или `BasicNackAsync` при ошибке).
9. `Task.Delay(Timeout.Infinite)` — держит hosted-сервис живым.

> [!warning] Scope на каждое сообщение
> `BackgroundService` — синглтон, `DbContext` — scoped и не потокобезопасен.
> Поэтому в обработчике открываем `IServiceScope` per-message.

## Типы очередей

| Тип | Суть | Когда |
|---|---|---|
| **Classic** | Хранится на одной ноде | Обучение, большинство задач |
| **Quorum** | Реплицируется между нодами (Raft) | Production, нельзя терять данные. `x-queue-type: quorum` |
| **Streams** | Append-only лог (как Kafka) | Большой объём, перечитывание, много читателей |

Свойства очереди при объявлении: `durable` (переживать рестарт), TTL,
max-length, **dead-letter exchange** (куда девать протухшие/отклонённые).

## План обучения

- [ ] Официальные туториалы (rabbitmq.com/tutorials) — 6 уроков, .NET-версии.
      *Оговорка: часть примеров на старом синхронном `IModel`, концепции те же.*
- [ ] Раздел Concepts в офиц. документации (модель AMQP, durability, ack).
- [ ] Практика на проекте:
    - [ ] настроить dead-letter exchange, посмотреть куда падают битые сообщения
    - [ ] добавить второй consumer, увидеть деление нагрузки
    - [ ] сделать fanout-обменник для алертов (температура выше порога)
    - [ ] уронить consumer, понаблюдать рост Ready на вкладке Queues
- [ ] Книга «RabbitMQ in Depth» (Gavin Roy) — для глубины.
- [ ] **Потом:** MassTransit — надстройка над RabbitMQ для .NET.
      Правильный порядок: сначала сырой `RabbitMQ.Client` (сейчас), потом MassTransit.

## Связанные заметки

- [[PostgreSQL для .NET]]
- [[ESP32 - продвинутый гайд]] — проект IoT-телеметрии (ESP32 → MQTT → RabbitMQ → .NET → PostgreSQL)
- [[Event-Driven Architecture и брокеры — курс/00 — Оглавление|Event-Driven Architecture и брокеры — курс]] — продолжение: quorum queues, streams, confirms, Kafka, outbox/inbox, MQTT-мост
