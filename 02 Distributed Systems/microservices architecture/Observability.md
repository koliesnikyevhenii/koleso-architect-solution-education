# Observability

> [!summary]
> Возможность по телеметрии понять внутреннее поведение системы: где задержалась операция, почему упала и каких пользователей затронула.

## Три основных сигнала

| Сигнал | На какой вопрос отвечает | Пример |
|---|---|---|
| Logs | Что произошло в конкретный момент? | Ошибка обработки документа с JobId |
| Metrics | Как система ведёт себя в целом? | Доля ошибок, длина очереди, p95 времени обработки |
| Traces | Через какие компоненты прошла операция? | API → SQL → публикация → consumer → внешний API |

Dashboard планировщика показывает его jobs. Он не обязательно объяснит, почему запрос пользователя не дошёл до job или почему внешний сервис принял запрос, а ответ потерялся.

## Какие идентификаторы нужны

`TraceId` связывает техническое выполнение. `OperationId`, `JobId`, `MessageId`, `SagaId` и бизнес-идентификатор помогают найти связанные попытки и процессы. Один retry может иметь отдельный span, оставаясь частью той же бизнес-операции.

Для очередей контекст нужно передавать в metadata и восстанавливать на consumer. Для долгих процессов и batch-сценариев могут быть уместны span links; не стоит насильно превращать многодневный процесс в один постоянно открытый span.

## Пример .NET

Иллюстрация ручного span; ActivitySource должен быть зарегистрирован в OpenTelemetry provider через `AddSource("Portal.Jobs")`, а exporter настроен отдельно:

```csharp
private static readonly ActivitySource Activities = new("Portal.Jobs");

public async Task RunAsync(Guid operationId, CancellationToken ct)
{
    using var activity = Activities.StartActivity("document.generate");
    activity?.SetTag("operation.id", operationId.ToString());

    try
    {
        await GenerateDocumentAsync(operationId, ct);
    }
    catch (Exception ex)
    {
        activity?.SetStatus(ActivityStatusCode.Error, ex.GetType().Name);
        logger.LogError(ex, "Generation failed for {OperationId}", operationId);
        throw;
    }
}
```

`StartActivity` может вернуть null, например без подписчика или при sampling. Код должен работать независимо от наличия телеметрии. Пример начинает span в текущем контексте; извлечение контекста сообщения выполняется отдельно.

## Что наблюдать у фоновых задач

- Возраст самого старого ожидающего задания и время ожидания в очереди.
- Длительность выполнения, частоту ошибок и количество retry.
- Задания, которые давно не меняли состояние.
- Возраст неотправленного Outbox и размер dead-letter очереди.
- Долю бизнес-операций, завершившихся в обещанный срок.

> [!warning]
> Не использовать JobId, email или OrderId как labels метрик: высокая кардинальность увеличит стоимость хранения. Такие значения уместнее в защищённых логах и traces. Не записывать токены, пароли и полные персональные payload.

OpenTelemetry помогает собирать и экспортировать телеметрию; для хранения, поиска и alerts нужен backend. Sampling означает, что traces могут покрывать не каждую операцию.

## Практика

- [ ] По OperationId найти API-запрос, job и обращение к внешней системе.
- [ ] Отличить длительное ожидание очереди от медленного выполнения.
- [ ] Настроить alert на рост возраста Outbox и проверить его искусственной остановкой relay.

Связи: [[TickerQ]], [[Transactional Outbox]], [[Saga Pattern]], [[Durable Execution]].

Источники: [OpenTelemetry signals](https://opentelemetry.io/docs/concepts/signals/), [OpenTelemetry .NET](https://opentelemetry.io/docs/languages/dotnet/).
