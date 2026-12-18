[[10 — MassTransit|← Урок 10]] · [[00 — Оглавление|Оглавление]] · Следующий: [[12 — MQTT для IoT и мост в AMQP]]

# Урок 11 — DLQ, poison messages и replay

> [!summary] Коротко
> **Poison message** — сообщение, которое не будет обработано никогда, сколько ни повторяй (битый JSON, неизвестная версия, нарушенный инвариант, баг). Без защиты оно крутится бесконечно, жжёт CPU и (при строгом порядке) блокирует свою partition. Решение — **классифицировать ошибки** (транзиентная → повтор с backoff; постоянная → сразу в DLQ), **ограничить попытки** (delivery limit, `MaxDeliveryCount`, `maxReceiveCount`), **парковать** в DLQ с причиной и контекстом, и иметь **процесс** разбора и **replay**: инструмент, runbook, метрики, владельца. DLQ без процесса — это просто мусорка с отложенным инцидентом.

## Цель

Спроектировать стратегию ошибок для каждого потока EventLab: классификацию, retry-лестницу, DLQ с метаданными, алерты и безопасный replay (включая перечитывание Kafka-лога).

## Термины

- **Transient / permanent error** — пройдёт сама (таймаут, 503, deadlock) / не пройдёт (валидация, неизвестный тип, баг).
- **Poison message** — сообщение с permanent error.
- **DLQ / DLX / dead-letter topic** — место для «мёртвых» сообщений в разных брокерах.
- **Retry ladder / retry topics** — цепочка очередей/топиков с растущей задержкой.
- **Parking lot** — DLQ для ручного разбора, в отличие от автоматического retry.
- **Redrive / replay** — возврат сообщений из DLQ в основной поток / повторная обработка истории.
- **Quarantine** — изоляция сообщений одного ключа/клиента, чтобы не блокировать остальных.

## Теория

### Классификация и маршрут

```mermaid
flowchart TB
    M[Сообщение] --> H{Обработка}
    H -->|OK| ACK[ack / commit]
    H -->|Transient| RT{попыток < N?}
    RT -->|да| BK[retry с backoff+jitter<br/>in-memory или через брокер] --> H
    RT -->|нет| DLQ[(DLQ + reason,<br/>exception, attempts,<br/>original topic/offset)]
    H -->|Permanent| DLQ
    DLQ --> AL[Алерт: count / age]
    AL --> TR[Разбор: fix code / fix data / discard]
    TR -->|после фикса| RD[Redrive / replay<br/>идемпотентно]
    RD --> M
```

| Ошибка | Пример | Действие |
|---|---|---|
| Транзиентная инфраструктуры | Таймаут БД, 503, rate limit | Retry с backoff (3–5 быстрых), потом delayed redelivery |
| Транзиентная данных | «Заказ ещё не реплицирован» | Delayed redelivery (минуты) |
| Десериализация / схема | Битый JSON, неизвестный `ce_type` | Сразу DLQ |
| Бизнес-инвариант | Отрицательное количество | Сразу DLQ (или событие `OrderRejected`) |
| Баг в коде | `NullReferenceException` | DLQ после N попыток; фикс + redrive |

### DLQ в разных брокерах

| Брокер | Механизм | Счётчик попыток | Особенности |
|---|---|---|---|
| RabbitMQ | DLX + `x-dead-letter-routing-key` | Quorum: `x-delivery-limit`, заголовок `x-delivery-count` | Заголовок `x-death` с историей; classic — без лимита |
| Azure Service Bus | Встроенная `$DeadLetterQueue` | `MaxDeliveryCount` | `DeadLetterReason`, `DeadLetterErrorDescription`; redrive — своим кодом / Service Bus Explorer |
| SQS | Redrive policy на другую очередь | `maxReceiveCount` | DLQ redrive в консоли/API (`StartMessageMoveTask`) |
| Kafka | Нет встроенного: свой `*.dlt` топик | Свой счётчик в заголовке | Брокер не знает о «неудаче» — всё делает consumer |
| MassTransit | `_error` очередь + заголовки `MT-Fault-*` | Retry/redelivery политики | Fault-события `Fault<T>` |

### Kafka: blocking vs non-blocking retry

- **Blocking**: consumer не двигает offset, ретраит на месте. Порядок сохраняется, но partition стоит (head-of-line, урок 7).
- **Non-blocking**: публикует в `orders.v1.retry-1m` → `retry-10m` → `orders.v1.dlt` и двигает offset. Throughput сохраняется, порядок по ключу — нет.
- Выбор — по требованию порядка конкретного потока.

### Replay

| Вид | Как | Риск |
|---|---|---|
| Redrive из DLQ | Сообщения возвращаются в основную очередь | Повторный poison, если фикс не задеплоен |
| Kafka replay | Новая consumer group или `reset-offsets --to-datetime` | Повторные эффекты → нужна идемпотентность (урок 6) |
| Event archive (EventBridge) | Replay в шину с фильтром | Доставка всем правилам → ограничьте целевыми |
| Rebuild projection | Сброс read-модели + чтение с начала лога / compacted-топика | Время, нагрузка; делать в новую таблицу и переключать |

## Практика

Классификация в consumer'е (сырой Kafka, non-blocking retry):

```csharp
public async Task ProcessAsync(ConsumeResult<string, byte[]> cr, CancellationToken ct)
{
    var attempt = cr.Message.Headers.TryGetLastBytes("x-attempt", out var a)
        ? int.Parse(Encoding.ASCII.GetString(a)) : 0;
    try
    {
        var evt = deserializer.Deserialize(cr.Message);           // может бросить SchemaException
        await handler.HandleAsync(evt, ct);
    }
    catch (Exception ex) when (IsPermanent(ex))
    {
        await deadLetter.SendAsync(cr, "orders.v1.dlt", ex, attempt, ct);
    }
    catch (Exception ex) when (attempt < 3)
    {
        var next = attempt switch { 0 => "orders.v1.retry-1m", 1 => "orders.v1.retry-10m", _ => "orders.v1.retry-1h" };
        await deadLetter.SendAsync(cr, next, ex, attempt + 1, ct);
    }
    catch (Exception ex)
    {
        await deadLetter.SendAsync(cr, "orders.v1.dlt", ex, attempt, ct);
    }
    consumer.StoreOffset(cr);   // offset двигается в любом случае — non-blocking
}

static bool IsPermanent(Exception ex) => ex is SchemaException or ValidationException
    or UnknownEventTypeException or JsonException;
```

Метаданные DLQ-сообщения — это половина ценности:

```csharp
var headers = new Headers
{
    { "dlq-original-topic", Encoding.UTF8.GetBytes(cr.Topic) },
    { "dlq-original-partition", BitConverter.GetBytes(cr.Partition.Value) },
    { "dlq-original-offset", BitConverter.GetBytes(cr.Offset.Value) },
    { "dlq-exception-type", Encoding.UTF8.GetBytes(ex.GetType().FullName!) },
    { "dlq-exception-message", Encoding.UTF8.GetBytes(Truncate(ex.Message, 1000)) },
    { "dlq-consumer-group", Encoding.UTF8.GetBytes("analytics") },
    { "dlq-failed-at", Encoding.UTF8.GetBytes(DateTimeOffset.UtcNow.ToString("O")) },
    { "x-attempt", Encoding.ASCII.GetBytes(attempt.ToString()) }
};
// + все оригинальные заголовки (ce_*, traceparent) — чтобы replay сохранил трассу и идентичность
```

Replay-инструмент — маленький CLI/админ-эндпоинт, а не «руками в UI»:

```csharp
// dotnet run --project tools/Replay -- --from orders.v1.dlt --filter "dlq-exception-type=*Timeout*" --dry-run
app.MapPost("/admin/dlq/{topic}/replay", async (string topic, ReplayRequest req, DlqReplayer r, CancellationToken ct) =>
{
    var result = await r.ReplayAsync(topic, req.Filter, req.MaxMessages, dryRun: req.DryRun, ct);
    return Results.Ok(result);   // сколько найдено / переотправлено / пропущено
}).RequireAuthorization("ops");
```

Kafka replay проекции (CLI):

```bash
# остановить consumers группы, затем:
/opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 \
  --group analytics --topic orders.v1 --reset-offsets --to-datetime 2026-12-01T00:00:00.000 --dry-run
# убедиться в плане → --execute
```

## Грабли

> [!warning] Бесконечный retry
> Classic queue + `BasicNack(requeue: true)` на исключении = poison крутится тысячи раз в секунду, логи забиты, остальные сообщения стоят. Всегда лимит.

> [!warning] DLQ без алерта
> Сообщения копятся неделями; когда заметили — retention DLQ истёк или контекст потерян. Алерт на `count > 0` для критичных потоков и на возраст старейшего сообщения.

> [!warning] Redrive до фикса
> Переотправили 10 000 сообщений, баг не исправлен — получили 10 000 повторных отказов и шум. Redrive после деплоя фикса, сначала на 10 сообщениях.

> [!warning] Replay с побочными эффектами
> Перечитали месяц `OrderPlaced` → отправили клиентам месяц писем. Внешние эффекты — только через идемпотентные ключи; для replay проекций — отдельный consumer без эффектов.

## 💡 Архитектор-угол

DLQ — это **операционный процесс**, а не очередь. В архитектурном документе для каждого потока должны быть: классификация ошибок, retry-лестница (и как она умножается с Polly), куда уходят мёртвые сообщения, кто получает алерт, runbook разбора, инструмент redrive и политика хранения (DLQ хранит PII — тоже предмет GDPR). Хороший критерий зрелости: on-call инженер может безопасно переотправить сообщения в 3 ночи по runbook, не читая код.

## Самопроверка

> [!question]- Чем poison message отличается от транзиентной ошибки и почему это важно?
> Poison не обработается никогда; ретраи только тратят ресурсы и блокируют поток. Его надо распознать и сразу отправить в DLQ, а транзиентную — повторить с backoff.

> [!question]- Почему в Kafka нет «встроенной DLQ»?
> Брокер не знает, обработал ли потребитель запись успешно: он только хранит лог и offsets. Неуспех — понятие потребителя, поэтому DLT реализуется в клиентском коде/фреймворке.

> [!question]- Blocking или non-blocking retry для потока платежей по заказу?
> Если важен порядок событий заказа — blocking (или parking по ключу), иначе non-blocking. Для платежей чаще blocking с parking по orderId.

> [!question]- Какие метаданные обязательно класть в DLQ-сообщение?
> Оригинальный топик/очередь и позицию, тип и текст исключения, число попыток, consumer, время, все оригинальные заголовки (id события, traceparent).

> [!question]- Как безопасно перестроить проекцию из Kafka?
> Новый consumer group в новую таблицу с начала лога (или compacted-топика), без внешних эффектов, затем переключение чтения и удаление старой таблицы.

## Задание

- [ ] Ввести классификацию ошибок и retry-лестницу для `orders.v1` (non-blocking) и `telemetry.ingest` (quorum delivery-limit → DLX).
- [ ] Написать `tools/Replay` с `--dry-run`, фильтром и лимитом.
- [ ] Сценарий: задеплоить баг (NRE на заказах с `currency = "ILS"`), набрать 200 сообщений в DLT, задеплоить фикс, сделать redrive — 0 потерь, 0 дублей эффектов.
- [ ] Перестроить проекцию `DailyRevenue` replay'ем в новую таблицу.
- [ ] Написать runbook «DLQ не пуста» на 1 страницу.
