[[06 — Delivery semantics|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — Schema evolution и contracts]]

# Урок 7 — Ordering и partitioning

> [!summary] Коротко
> **Глобальный порядок** и **горизонтальное масштабирование** несовместимы — выбираете **порядок по ключу** (по заказу, по устройству). Каждый брокер даёт этот механизм под своим именем: Kafka — partition key, ASB — `SessionId`, SQS FIFO — `MessageGroupId`, RabbitMQ — Single Active Consumer / consistent-hash exchange / stream partitions. Но порядок легко потерять уже *после* брокера: ретраи, параллельная обработка, DLQ, несколько издателей. Поэтому зрелые системы делают потребителя **устойчивым к беспорядку** (версии, «последний пишет по timestamp», state machines), а порядок брокера — оптимизация, а не опора.

## Цель

Уметь определить, где порядок действительно нужен, выбрать ключ партиционирования, посчитать число partitions и спроектировать consumer, корректный даже при нарушении порядка.

## Термины

- **Total order** — один порядок для всех сообщений (= один поток, не масштабируется).
- **Per-key order** — порядок только среди сообщений с одним ключом.
- **Partition / message group / session** — единица порядка и параллелизма.
- **Hot key / hot partition** — ключ, на который приходится непропорционально много трафика.
- **Head-of-line blocking** — одно застрявшее сообщение блокирует всю свою partition/группу.
- **Out-of-order tolerant consumer** — обработчик, дающий верный результат при любом порядке.
- **Sequence number / version** — монотонный номер события в рамках агрегата.

## Теория

### Где теряется порядок

```mermaid
flowchart LR
    subgraph Pub[Издатели]
      A1[Api инстанс 1] 
      A2[Api инстанс 2]
    end
    A1 -->|v2 отправлен раньше| B[(Broker partition)]
    A2 -->|v1 отправлен позже| B
    B --> C{Consumer}
    C -->|v1 упал → retry позже| R[Retry / DLQ]
    C -->|параллельно 8 потоков| X[Обработка]
    R -.->|v1 после v3| X
```

1. **Несколько издателей** одного агрегата без координации — порядок «записи в брокер» ≠ порядок событий. Лечение: события публикует outbox **в порядке id** одним relay на ключ/partition.
2. **Ретраи producer'а** без идемпотентности (Kafka `max.in.flight > 1` без `enable.idempotence`) — переставляют сообщения.
3. **Retry-топики и DLQ** — сообщение уходит «на потом», следующие идут вперёд.
4. **Параллелизм в consumer'е** — `Parallel.ForEachAsync` по батчу из одной partition.
5. **Redelivery** в RabbitMQ при нескольких consumer'ах — возвращённое сообщение может получить другой consumer позже.

### Механизмы по брокерам

| Брокер | Ключ порядка | Параллелизм | Подводный камень |
|---|---|---|---|
| Kafka | Message key → partition | = числу partitions на группу | Нельзя уменьшить partitions; рост — перемешивание ключей |
| Azure Service Bus | `SessionId` | `MaxConcurrentSessions` | Сущность с `RequiresSession` требует `SessionId` у всех |
| SQS FIFO | `MessageGroupId` | Число активных групп | Пока сообщение группы в полёте, группа заблокирована |
| RabbitMQ | Одна очередь + SAC; или consistent-hash exchange → N очередей с SAC; super streams | = число очередей | Обычная очередь с N consumer'ами порядок не держит |
| EventBridge / SNS standard | Нет | — | Порядок не гарантирован вообще |

### Сколько partitions

Грубая формула: `partitions = max(target_throughput / throughput_одного_consumer'а, target_throughput / throughput_одной_partition_на_запись) × запас 2–3`. Плюс ограничения: каждая partition — файлы, память, время failover'а. Для типичного .NET-сервиса заказов 6–24 partitions — разумно; 1000 partitions «на вырост» — плохо.

### Head-of-line blocking

Строгий порядок означает: если сообщение ключа K не обрабатывается, **все** следующие сообщения K ждут. Варианты политики:
- **Block** — ждать и ретраить (правильно для денег, неприятно для latency).
- **Park key** — отложить сообщение *и все последующие этого ключа* в «parking lot», остальные ключи идут дальше.
- **Skip + compensate** — пропустить в DLQ, дальше обрабатывать, потом reconcile.

### Consumer, устойчивый к беспорядку

| Техника | Пример |
|---|---|
| Версия агрегата | Событие несёт `Version`; применяем только `Version == current + 1`, раньше — откладываем, меньше — игнорируем |
| Last-writer-wins по времени источника | Телеметрия: `UPDATE ... WHERE measured_at < @measuredAt` |
| State machine с допустимыми переходами | `Shipped` до `Paid` → сохраняем «ожидает оплаты» и доигрываем |
| Коммутативные операции | Счётчики, множества (`INSERT ... ON CONFLICT DO NOTHING`) |

## Практика

Ключи в EventLab:

| Поток | Ключ | Почему |
|---|---|---|
| `orders.v1` (Kafka) | `orderId` | Порядок жизненного цикла заказа |
| `telemetry` (RabbitMQ / Kafka) | `deviceId` | Порядок замеров устройства; tenantId — hot key |
| `devices.state` (compacted) | `deviceId` | Последнее состояние |
| Команды устройству (MQTT) | топик `devices/{id}/cmd` | Один подписчик-устройство |

Применение событий с версией:

```csharp
public async Task ApplyAsync(OrderEventEnvelope e, CancellationToken ct)
{
    var view = await db.OrderViews.FindAsync([e.OrderId], ct)
               ?? new OrderView { OrderId = e.OrderId, Version = 0 };

    if (e.Version <= view.Version) return;                        // дубль или старьё
    if (e.Version > view.Version + 1)
    {
        await parking.ParkAsync(e, ct);                            // дыра: ждём пропущенное
        return;
    }

    view.Apply(e);                                                 // Version = e.Version
    db.Update(view);
    await db.SaveChangesAsync(ct);                                 // + optimistic concurrency token
    await parking.ReleaseNextAsync(e.OrderId, view.Version, ct);   // доиграть отложенные
}
```

Параллельная обработка **с сохранением порядка по ключу** внутри одного Kafka-consumer'а — шардирование по ключу на `Channel<T>`:

```csharp
var lanes = Enumerable.Range(0, 8)
    .Select(_ => Channel.CreateBounded<ConsumeResult<string, byte[]>>(256)).ToArray();

// producer-петля
var cr = consumer.Consume(ct);
var lane = lanes[(int)((uint)cr.Message.Key.GetHashCode() % (uint)lanes.Length)];
// ⚠️ string.GetHashCode рандомизирован между процессами — внутри процесса ОК,
// для межпроцессного шардирования используйте стабильный хэш (XxHash32)
await lane.Writer.WriteAsync(cr, ct);

// 8 worker'ов, каждый читает свой lane последовательно → порядок по ключу сохранён.
// Offset коммитим только до минимального обработанного во всех lanes (watermark) — иначе потеря.
```

> Готовые решения: Confluent Parallel Consumer (Java), в .NET — собственный код или фреймворки; MassTransit для Kafka Rider умеет `ConcurrentMessageLimit` с партиционированием по ключу ⚠️.

## Грабли

> [!warning] «Нам нужен глобальный порядок»
> Почти всегда нужен порядок по сущности. Глобальный — это один partition, один consumer, и потолок throughput навсегда.

> [!warning] Retry-топик ломает порядок
> Паттерн «main → retry-5s → retry-1m → DLQ» отлично работает для независимых сообщений и разрушает порядок по ключу. Для упорядоченных потоков — блокирующий retry или parking по ключу.

> [!warning] Timestamp издателя как порядок
> Часы разных инстансов расходятся. Last-writer-wins допустим по времени *источника данных* (датчика) для телеметрии, но не для бизнес-событий из разных инстансов — там версия.

> [!warning] Добавили partitions в проде
> Ключ переехал в новую partition; события до и после переезда читаются разными consumer'ами параллельно. Делать только с паузой издателей до дочитки или через новый топик.

## 💡 Архитектор-угол

Порядок — **требование бизнеса**, а не свойство брокера. На воркшопе с аналитиком/PO спроси: «что сломается, если `OrderCancelled` придёт раньше `OrderPlaced`?» Если ответ «ничего, мы отобразим отменённый» — порядок не нужен, нужна идемпотентность. Если «спишем деньги за отменённый» — нужен ключ, версия и политика head-of-line. Записывай это в AsyncAPI-описание канала (урок 9): ключ партиционирования — часть контракта.

## Самопроверка

> [!question]- Почему глобальный порядок не масштабируется?
> Он требует одной последовательности обработки: один partition / одна очередь / один consumer. Любой параллелизм вводит недетерминированное чередование.

> [!question]- Как получить порядок по ключу в RabbitMQ?
> Consistent-hash exchange раскладывает по N очередям по хэшу routing key, на каждой очереди — Single Active Consumer. Либо super streams.

> [!question]- Что такое head-of-line blocking и как с ним жить?
> Застрявшее сообщение блокирует все последующие своей partition/группы. Варианты: блокирующий retry, parking по ключу, skip в DLQ + reconcile — выбор зависит от цены беспорядка.

> [!question]- Почему offset нельзя коммитить сразу после обработки в «быстром» lane?
> Другой lane мог ещё не обработать более ранний offset той же partition; commit большего offset'а при падении потеряет необработанные сообщения. Коммитится watermark — минимум по lanes.

> [!question]- Как сделать проекцию устойчивой к беспорядку без брокерного порядка?
> Версия агрегата в событии + применение только следующей версии (с откладыванием), или коммутативные/LWW-операции, где это допустимо доменом.

## Задание

- [ ] Включить в `OrderPlaced/Paid/Shipped/Cancelled` поле `Version` и реализовать проекцию `OrderView` с parking.
- [ ] Эксперимент: Orders.Relay в 2 инстанса без `SKIP LOCKED`-порядка — поймать нарушение порядка в Kafka и объяснить его.
- [ ] Реализовать 8 lanes с watermark-коммитом в Analytics.Worker; сравнить throughput с последовательной обработкой.
- [ ] Сгенерировать «hot device» (50% трафика) и посмотреть лаг по partitions (`kafka-consumer-groups.sh --describe`).
