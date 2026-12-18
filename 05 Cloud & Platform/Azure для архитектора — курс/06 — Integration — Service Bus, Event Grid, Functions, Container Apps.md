[[05 — Данные — Azure SQL, Cosmos DB, Blob, Redis|← Урок 5]] · [[00 — Оглавление|Оглавление]] · Следующий: [[07 — Microsoft Foundry, Azure OpenAI и AI Search для RAG]]

# Урок 6 — Integration: Service Bus, Event Grid, Functions, Container Apps

> [!summary] Коротко
> **Service Bus** — брокер **сообщений-команд** (очереди, топики, сессии, DLQ, транзакции) — аналог SQS+SNS с «enterprise»-фичами. **Event Grid** — маршрутизатор **событий-фактов** (push, фильтры, ретраи) — аналог EventBridge. **Event Hubs** — поток телеметрии (аналог Kinesis/Kafka). Compute для обработчиков: **Azure Functions** (Flex Consumption, isolated worker, Durable Functions) или **Container Apps** (контейнеры + KEDA-скейлинг, scale-to-zero). Главное решение архитектора — не «какой сервис», а **семантика**: команда или событие, at-least-once и идемпотентность, кто владеет порядком.

## Цель

Выбрать messaging- и compute-сервис для каждой интеграции SiteHub, реализовать обработку сабмитов форм через Service Bus → Function с идемпотентностью и DLQ, а события публикации контента — через Event Grid.

## Термины

- **Queue / Topic / Subscription** (Service Bus) — точка-точка / pub-sub с фильтрами на подписках.
- **PeekLock** — сообщение блокируется на время обработки; `Complete` / `Abandon` / `DeadLetter`.
- **MaxDeliveryCount** — после N неудачных доставок сообщение уходит в **DLQ**.
- **Sessions** — упорядоченная обработка по `SessionId` (FIFO внутри сессии).
- **Duplicate detection** — окно, в котором сообщение с тем же `MessageId` отбрасывается.
- **Event Grid system topic** — события Azure-ресурсов (Blob created и т.п.); **custom topic / namespace** — свои события (CloudEvents).
- **Flex Consumption** — текущий serverless-план Functions с VNet integration и always-ready инстансами ⚠️.
- **Durable Functions** — оркестрации с checkpoint/replay поверх Functions.
- **Container Apps** — serverless-контейнеры на базе Kubernetes + KEDA + Dapr (опционально), без управления кластером.

## Теория

### Команда или событие

```mermaid
flowchart LR
    subgraph Команды["Команды: «сделай»"]
      F[Форма на сайте] -->|SubmitForm| Q[[Service Bus queue<br/>form-submissions]]
      Q --> FP[Function FormProcessor]
      FP --> CRM[(CRM API)]
      Q -. MaxDeliveryCount .-> DLQ[[DLQ]]
    end
    subgraph События["События: «случилось»"]
      ADM[Umbraco backoffice] -->|ContentPublished| EG{{Event Grid topic}}
      EG --> IDX[Indexer → AI Search]
      EG --> CDN[Purge Front Door cache]
      EG --> WH[Webhook клиента]
    end
```

| Критерий | Service Bus | Event Grid | Event Hubs |
|---|---|---|---|
| Семантика | Команда / работа | Факт / уведомление | Поток телеметрии |
| Модель | Pull (receiver) | Push (HTTP/handler) ⚠️ + pull в namespaces | Pull, партиции, offset |
| Порядок | Sessions | Нет гарантий | Внутри партиции |
| DLQ | Да, встроенный | Dead-letter в Blob | Нет (offset) |
| Хранение | до TTL сообщения | ~24 ч ретраев ⚠️ | 1–90 дней |
| AWS | SQS + SNS (Amazon MQ) | EventBridge | Kinesis / MSK |

Правило: если у сообщения **один владелец обработки и его нельзя потерять** — Service Bus. Если это **факт, на который могут подписаться многие** — Event Grid. Если это **миллионы точек телеметрии** — Event Hubs.

### At-least-once — везде

Ни Service Bus (PeekLock), ни Event Grid не дают exactly-once. Повтор случится: истёк lock, упал инстанс, Event Grid не получил 200 вовремя. Значит, обработчик **идемпотентен** ([[Idempotency]], [[At-Least-Once Delivery]]), а публикация из транзакции с БД — через [[Transactional Outbox]], иначе «сохранили в БД, но не отправили» или наоборот.

### Functions vs Container Apps

| | Functions (Flex Consumption) | Container Apps |
|---|---|---|
| Единица | Функция с триггером | Контейнер (любой процесс) |
| Скейлинг | По триггерам, до 0 | KEDA-скейлеры, до 0 |
| Долгие задачи | Лимит времени ⚠️ (Durable — для оркестраций) | Jobs без лимита, long-running |
| Модель кода | Isolated worker, привязки | Обычный ASP.NET Core / Worker Service |
| Когда | Event-glue, короткие обработчики | Микросервисы, API, воркеры с зависимостями, переносимость в AKS |
| AWS | Lambda | ECS Fargate / App Runner |

Для SiteHub: `FormProcessor` и `ContentIndexer` — Functions (мало кода, триггеры из коробки). Если команда хочет один стек с AKS/EKS и тестировать воркеры локально как обычные `BackgroundService` — Container Apps. **Durable Functions** берём, когда появляется многошаговый процесс с ожиданием (например, «форма → модерация человеком → CRM → письмо»), это прямой аналог Step Functions ([[Durable Execution]], [[Saga Pattern]]).

## Практика

Function `FormProcessor` (.NET 10 isolated worker, Service Bus trigger, ручной settle):

```csharp
public sealed class FormProcessor(
    ICrmClient crm, IProcessedStore processed, ILogger<FormProcessor> log)
{
    [Function(nameof(FormProcessor))]
    public async Task Run(
        [ServiceBusTrigger("form-submissions", Connection = "ServiceBus", AutoCompleteMessages = false)]
        ServiceBusReceivedMessage message,
        ServiceBusMessageActions actions,
        CancellationToken ct)
    {
        var submission = message.Body.ToObjectFromJson<FormSubmission>()!;

        // идемпотентность: MessageId = id сабмита, ставится отправителем
        if (await processed.ExistsAsync(message.MessageId, ct))
        {
            await actions.CompleteMessageAsync(message, ct);
            return;
        }

        try
        {
            await crm.CreateLeadAsync(submission, idempotencyKey: message.MessageId, ct);
            await processed.MarkAsync(message.MessageId, ct);
            await actions.CompleteMessageAsync(message, ct);
        }
        catch (CrmValidationException ex) // не лечится ретраем
        {
            log.LogWarning(ex, "Invalid submission {Id}", message.MessageId);
            await actions.DeadLetterMessageAsync(message,
                deadLetterReason: "Validation", deadLetterErrorDescription: ex.Message, cancellationToken: ct);
        }
        // прочие исключения → сообщение вернётся после lock timeout, до MaxDeliveryCount
    }
}
```

`local.settings.json` / app settings без строки подключения — identity-based connection:

```json
{
  "ServiceBus__fullyQualifiedNamespace": "sb-sitehub.servicebus.windows.net",
  "ServiceBus__clientId": "<user-assigned MI client id>",
  "ServiceBus__credential": "managedidentity"
}
```

Отправка из Umbraco (notification handler на сабмит формы) с duplicate detection:

```csharp
await sender.SendMessageAsync(new ServiceBusMessage(BinaryData.FromObjectAsJson(form))
{
    MessageId = form.SubmissionId.ToString(), // одинаковый при ретрае → дубль отбросит брокер
    Subject = "FormSubmitted",
    ContentType = "application/json"
}, ct);
```

Публикация события в Event Grid при публикации контента:

```csharp
public sealed class PublishedHandler(EventGridPublisherClient eg)
    : INotificationAsyncHandler<ContentPublishedNotification>
{
    public async Task HandleAsync(ContentPublishedNotification n, CancellationToken ct)
    {
        var events = n.PublishedEntities.Select(c => new CloudEvent(
            source: "/sitehub/umbraco", type: "SiteHub.Content.Published",
            jsonSerializableData: new { c.Key, c.ContentType.Alias, Culture = c.PublishedCultures })
        { Id = $"{c.Key}:{c.VersionId}" });
        await eg.SendEventsAsync(events, ct);
    }
}
```

Bicep — очередь с DLQ-политикой:

```bicep
resource q 'Microsoft.ServiceBus/namespaces/queues@2022-10-01-preview' = {
  parent: sb
  name: 'form-submissions'
  properties: {
    maxDeliveryCount: 5
    lockDuration: 'PT1M'
    requiresDuplicateDetection: true
    duplicateDetectionHistoryTimeWindow: 'PT1H'
    deadLetteringOnMessageExpiration: true
    defaultMessageTimeToLive: 'P7D'
  }
}
```

## Грабли

> [!warning] Ручной settle при `AutoCompleteMessages = true`
> Если оставить auto-complete и вызвать `DeadLetterMessageAsync`, рантайм попытается завершить уже settled-сообщение → исключение в логах и путаница. Выбери одно.

> [!warning] Lock duration меньше времени обработки
> CRM отвечает 90 с, lock — 60 с → сообщение доставляется второй раз параллельно. Либо увеличь lock, либо обновляй его, либо делай обработку быстрой и асинхронной.

> [!warning] Event Grid handler отвечает медленно
> Event Grid ждёт быстрый 2xx и ретраит. Тяжёлую работу в webhook не делай — положи в очередь и ответь сразу.

> [!warning] DLQ, на которую никто не смотрит
> DLQ без алерта = тихая потеря лидов клиента. Метрика `DeadletteredMessages` > 0 → алерт и runbook «как переотправить».

> [!warning] Basic tier Service Bus
> В Basic нет топиков, сессий и duplicate detection ⚠️ — для прода берут Standard (или Premium для VNet/private endpoint и изоляции).

## 💡 Архитектор-угол

Нарисуй для каждого потока **контракт доставки**: кто владелец сообщения, гарантия (at-least-once), ключ идемпотентности, порядок (нужен ли — обычно нет), что попадает в DLQ и кто это разбирает. Переносимость между облаками даёт не «абстракция над брокерами», а одинаковые семантические решения: SiteHub на Service Bus и OrderFlow на SQS (из [[AWS для архитектора (SAA) — курс/00 — Оглавление|AWS-курса]]) должны иметь одинаковые ответы на эти пять вопросов. Premium Service Bus нужен из-за сети (private endpoint), а не из-за нагрузки — частая причина неожиданного счёта.

## Самопроверка

> [!question]- Сабмит формы — Service Bus или Event Grid? Почему?
> Service Bus: это команда с одним владельцем обработки, её нельзя потерять, нужны DLQ, ретраи и duplicate detection.

> [!question]- Как сделать обработчик безопасным к повторной доставке?
> Стабильный `MessageId` от отправителя, проверка в хранилище обработанных ключей до побочного эффекта, idempotency key в вызов CRM; duplicate detection брокера — только дополнительный слой.

> [!question]- Когда Durable Functions, а когда Container Apps?
> Durable — для многошаговых оркестраций с ожиданием и компенсациями внутри Functions. Container Apps — для сервисов/воркеров как обычных контейнеров, долгих задач и переносимости в Kubernetes.

> [!question]- Зачем Premium Service Bus, если нагрузка маленькая?
> Private endpoint/VNet и изоляция ресурсов есть только в Premium ⚠️. Решение диктуется сетевыми требованиями, не объёмом.

> [!question]- AWS-аналоги Service Bus topic и Event Grid?
> SNS + SQS (topic/subscription с фильтрами), EventBridge (маршрутизация событий с фильтрами).

## Задание

- [ ] Service Bus Standard (или Premium за private endpoint) с очередью `form-submissions` из Bicep выше; identity-based connection, без SAS.
- [ ] Function `FormProcessor` с идемпотентностью и DLQ; сценарий: CRM-заглушка падает 3 раза → сообщение обработано один раз; невалидная форма → DLQ.
- [ ] Event Grid custom topic `SiteHub.Content.Published` из Umbraco; подписка → Function, которая пока только логирует (индексатор будет в уроке 7).
- [ ] Алерт на `DeadletteredMessages > 0` + runbook «переотправка из DLQ».
