[[02 — Strategic DDD — subdomains и ubiquitous language|← Урок 2]] · [[00 — Оглавление|Оглавление]] · Следующий: [[04 — Bounded contexts и context mapping]]

# Урок 3 — Event Storming

> [!summary] Коротко
> Event Storming (Alberto Brandolini) — воркшоп, в котором бизнес и разработчики выкладывают на длинную стену **доменные события** (оранжевые стикеры, прошедшее время) в хронологическом порядке, а потом обогащают их командами, акторами, политиками, внешними системами и read models. Три уровня: **Big Picture** (весь бизнес, ищем границы и проблемы) → **Process Level** (один процесс целиком) → **Design Level** (агрегаты и инварианты, почти код). Это самый быстрый способ найти bounded contexts и вытащить ubiquitous language из людей.

## Цель

Уметь подготовить и провести Event Storming в Miro (или на стене), знать нотацию и что получать на выходе каждого уровня.

## Термины

- **Domain event** 🟧 — что-то значимое для бизнеса уже произошло: `Order Submitted`.
- **Command** 🟦 — намерение/решение, которое вызывает событие: `Submit Order`.
- **Actor** 🟨 (маленький) — кто подаёт команду: Customer, Warehouse operator.
- **Aggregate / System** 🟨 (большой) — что принимает команду и решает; на design level — агрегат.
- **Policy** 🟪 — реакция «когда X, тогда Y»: «Когда заказ оформлен — зарезервировать товар».
- **External system** 🩷 — Stripe, SES, ERP.
- **Read model** 🟩 — информация, нужная актору для решения.
- **Hot spot** 🟥 — вопрос, конфликт, боль, неизвестное.
- **Pivotal event** — событие, разделяющее фазы процесса (часто граница контекста).

## Теория

### Три уровня

| Уровень | Кто в комнате | Длительность | Результат |
|---|---|---|---|
| **Big Picture** | Все: бизнес, поддержка, разработка, 8–20 человек | 3–6 ч | Таймлайн всего бизнеса, hot spots, pivotal events, кандидаты в контексты |
| **Process Level** | Владелец процесса + команда, 4–8 | 2–4 ч | Полный процесс с командами, политиками, read models; «правило цвета» соблюдается |
| **Design Level** | Команда разработки + эксперт | 1–3 ч на процесс | Агрегаты, инварианты, имена команд/событий для кода |

### Грамматика процесса

```mermaid
flowchart LR
    A[🟨 Actor] --> RM[🟩 Read model]
    RM --> A
    A --> C[🟦 Command]
    C --> AG[🟨 Aggregate / System]
    AG --> E[🟧 Domain event]
    E --> P[🟪 Policy]
    P --> C2[🟦 Command]
    E --> RM2[🟩 Read model]
    ES[🩷 External system] --> E2[🟧 Event]
```

Process Level проверяется этой «грамматикой»: после события идёт либо политика, либо read model; перед событием — команда и агрегат/система. Дыра в грамматике = неизвестная часть процесса → hot spot.

### Big Picture: ход сессии

1. **Chaotic exploration** (30–45 мин). Каждый пишет события, которые знает, и клеит куда кажется уместным. Никаких обсуждений, только стикеры.
2. **Enforce timeline** (30–60 мин). Выстраиваем хронологию, убираем дубли, спорим о формулировках — здесь рождается UL.
3. **Pivotal events и swimlanes.** Находим 3–6 ключевых событий (`Order Submitted`, `Payment Captured`, `Order Shipped`) — между ними фазы.
4. **People and systems.** Добавляем акторов и внешние системы.
5. **Hot spots.** Красным всё, что болит или непонятно. Голосование точками — что самое важное.
6. **Границы.** Обводим области, где язык и ответственные люди одинаковые, — кандидаты в bounded contexts.

### Как события выдают границы контекстов

- Меняется **язык**: в Orders «заказ», на складе — «задание на сборку».
- Меняется **ответственный человек/отдел**.
- **Pivotal event** с асинхронной паузой (оплата пришла через минуты).
- Одно и то же событие в двух местах с разным смыслом → два контекста.

### Miro / доска: рабочий процесс

| Шаг | Как в Miro |
|---|---|
| Подготовка | Шаблон «Event Storming» (есть в Miroverse ⚠️ названия шаблонов меняются) или своя легенда цветов в левом верхнем углу; горизонтальная стрелка времени на 10+ экранов |
| Стикеры | Заранее создай по 30 стикеров каждого цвета в «палитре», участники копируют Alt+drag |
| Онлайн-фасилитация | Таймер Miro, голосование (Voting), «Bring everyone to me»; камеры включены |
| Фиксация | Frames на каждую фазу; экспорт в PDF + фото в `docs/event-storming/` |
| Переход в код | Design-level стикеры → имена `record`-событий и команд (см. Практику) |

Офлайн: рулон бумаги 8–10 м, маркеры, стикеры 76×76 нужных цветов, **никаких стульев** (люди сидят — энергия падает).

## Практика

Фрагмент Process Level для Shop (то, что должно появиться на доске):

```text
🟨Customer → 🟩Cart with prices → 🟦Submit Order → 🟨Order → 🟧Order Submitted
🟧Order Submitted → 🟪"when order submitted, reserve stock" → 🟦Reserve Stock → 🟨StockItem
    → 🟧Stock Reserved  | 🟧Stock Reservation Failed
🟧Stock Reserved → 🟪"when stock reserved, charge payment" → 🟦Charge Payment → 🩷Stripe
    → 🟧Payment Captured | 🟧Payment Failed
🟧Payment Failed → 🟪"compensate: release stock" → 🟦Release Stock → 🟧Stock Released
🟧Payment Captured → 🟪"confirm order" → 🟧Order Confirmed → 🟪notify → 🩷SES
🟥 Что если резерв истёк до оплаты? 🟥 Частичный резерв — разрешён?
```

Design Level → код. Стикеры напрямую становятся типами:

```csharp
// Orders context — команды и события из стикеров
public sealed record SubmitOrder(Guid CustomerId, IReadOnlyList<OrderLineDto> Lines);
public sealed record OrderSubmitted(Guid OrderId, Guid CustomerId, decimal Total, string Currency, DateTimeOffset At);
public sealed record OrderConfirmed(Guid OrderId, DateTimeOffset At);

// Inventory context
public sealed record ReserveStock(Guid OrderId, IReadOnlyList<ReservationLine> Lines);
public sealed record StockReserved(Guid OrderId, DateTimeOffset ExpiresAt);
public sealed record StockReservationFailed(Guid OrderId, string Reason);

// Policy = обработчик события, отдающий команду (в Orders; команда уходит в Inventory через outbox — уроки 7–8)
internal sealed class ReserveStockWhenOrderSubmitted(IIntegrationEventPublisher outbox)
{
    public Task Handle(OrderSubmitted e, CancellationToken ct)
    {
        outbox.Send(new ReserveStock(e.OrderId, /* lines из заказа */ []));
        return Task.CompletedTask;
    }
}
```

Hot spot «резерв истёк до оплаты» становится явным событием `StockReservationExpired` и веткой саги — это то, что обычно находят только в проде.

## Грабли

> [!warning] Разработчики пишут «события» CRUD
> `OrderUpdated`, `RecordSaved`, `StatusChanged` — это не доменные события. Спрашивай «что именно произошло для бизнеса?» → `OrderShippingAddressCorrected`.

> [!warning] Фасилитатор моделирует сам
> Если ты сам клеишь 80% стикеров — получишь свою модель, а не бизнеса. Задача фасилитатора — вопросы, тайминг и правило «сначала события».

> [!warning] Нет нужных людей
> Big Picture без людей из поддержки, склада, финансов — это гадание. Лучше отменить, чем провести без них.

> [!warning] Сразу на Design Level
> Прыжок к агрегатам без Big Picture закрепляет неправильные границы. Агрегаты двигать легко, контексты — дорого.

> [!warning] Доска умерла после воркшопа
> Сфотографировали и забыли. Минимум: глоссарий обновлён, hot spots превращены в вопросы/тикеры, context map нарисован.

## 💡 Архитектор-угол

Event Storming — лучший **пресейл- и discovery-инструмент** для агентства: за полдня с клиентом ты получаешь общий язык, список рисков (hot spots) и обоснованную основу для оценки. Hot spots — это готовый список вопросов к клиенту и рисков в оценке. Ещё один бонус для AI-эпохи: фото/экспорт доски + глоссарий — отличный контекст для Claude при генерации спеки и плана фаз. Агент, которому дали события и политики, пишет на порядок более точный код, чем агент с «сделай заказы».

## Самопроверка

> [!question]- Чем отличаются три уровня Event Storming?
> Big Picture — весь бизнес, широкая аудитория, ищем фазы, границы, боли. Process Level — один процесс с полной грамматикой (команды, политики, read models). Design Level — агрегаты и инварианты для кода.

> [!question]- Что такое policy и как она выглядит в коде?
> Реакция «когда событие X — выполнить команду Y». В коде — обработчик события, который вызывает команду (в другом модуле — через контракт), или шаг саги.

> [!question]- Как по доске найти кандидатов в bounded contexts?
> По смене языка, смене ответственных людей, по pivotal events с асинхронными паузами, по одинаковым словам с разным смыслом.

> [!question]- Почему `OrderUpdated` — плохое событие?
> Оно не говорит, что произошло для бизнеса; подписчикам приходится сравнивать состояния. Нужен конкретный факт с бизнес-смыслом.

> [!question]- Что делать с hot spots после сессии?
> Превратить в вопросы к эксперту/клиенту, риски в оценке или явные события/ветки процесса (как `StockReservationExpired`).

## Задание

- [ ] Проведи Event Storming Process Level для Shop в Miro (можно соло, но лучше с коллегой в роли «бизнеса»): от «клиент оформил заказ» до «заказ подтверждён / отменён».
- [ ] Минимум 3 hot spots и решение по каждому.
- [ ] Экспорт доски в `docs/event-storming/order-processing.pdf`; перенеси команды и события в глоссарий.
- [ ] Обведи кандидатов в контексты — это вход для урока 4.
