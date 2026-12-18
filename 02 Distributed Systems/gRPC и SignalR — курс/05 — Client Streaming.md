[[04 — Server Streaming|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Bidirectional Streaming]]

# Урок 5 — Client Streaming

> [!summary] Коротко
> **Client streaming**: клиент отправляет **поток** сообщений, сервер читает их по мере поступления и в конце отвечает **одним** сообщением-итогом. Сценарии: пакетная заливка телеметрии с борта после потери связи, загрузка файла чанками, bulk-импорт. Клиент обязан вызвать `RequestStream.CompleteAsync()` — иначе сервер будет ждать вечно.

## Цель

Реализовать `UploadTelemetry`: робот копит телеметрию офлайн и при восстановлении связи заливает её одним стримом; сервер пишет в БД батчами и возвращает сводку. Разобрать идемпотентность, частичный успех и лимиты.

## Термины

- **`IAsyncStreamReader<T> requestStream`** — серверная сторона: `ReadAllAsync(ct)`.
- **`AsyncClientStreamingCall<TReq, TResp>`** — клиент: `RequestStream` (`WriteAsync`, `CompleteAsync`), `ResponseAsync` / `await call`.
- **Half-close** — клиент закончил отправку (`END_STREAM` в своём направлении), но ещё ждёт ответ.
- **Chunking** — деление больших данных на сообщения (обычно 16–64 KB для `bytes`).
- **Partial success** — часть записей принята, часть отклонена; отражается в ответе, а не в статусе.

## Теория

```mermaid
sequenceDiagram
    participant R as Robot (client)
    participant A as Fleet.Api
    participant DB as DB
    R->>A: HEADERS (UploadTelemetry, x-upload-id: u-123)
    loop буфер с борта
        R->>A: DATA Telemetry #1..N
        A->>A: валидация, батч 500
        A->>DB: bulk insert батча
    end
    R->>A: END_STREAM (CompleteAsync)
    A->>DB: последний батч
    A->>R: DATA UploadSummary {accepted, rejected} + trailers OK
```

### Когда client streaming, а не unary с массивом

| | Unary `repeated` | Client streaming |
|---|---|---|
| Размер | ≤ `MaxReceiveMessageSize` (4 MB) | Неограниченно, по сообщению |
| Память сервера | Всё сообщение целиком | По одному сообщению / батчу |
| Начало обработки | После получения всего | Сразу |
| Простота, ретраи | Проще, ретраится целиком | Сложнее, частичная обработка |

Если данных «до сотен KB» — unary с `repeated` проще. Client streaming нужен, когда данные **большие или поступают постепенно**.

### Идемпотентность заливки

Связь рвётся посреди заливки → робот повторит. Чтобы не задвоить:
- у каждой записи уникальный ключ (`robot_id` + `seq` / `at`) → `INSERT ... ON CONFLICT DO NOTHING`;
- или `upload_id` в metadata + таблица прогресса «до какого seq принято» → повтор продолжает с места обрыва.

См. [[Idempotency]].

## Практика

### Сервер

```csharp
public override async Task<UploadSummary> UploadTelemetry(
    IAsyncStreamReader<Telemetry> requestStream, ServerCallContext context)
{
    var ct = context.CancellationToken;
    var robotFromToken = context.GetHttpContext().User.FindFirst("robot_id")?.Value; // урок 11
    var batch = new List<TelemetryRow>(500);
    int accepted = 0, rejected = 0;

    await foreach (var t in requestStream.ReadAllAsync(ct))
    {
        if (t.RobotId != robotFromToken || t.At is null) { rejected++; continue; }

        batch.Add(TelemetryRow.From(t));
        if (batch.Count == 500)
        {
            accepted += await repo.InsertIgnoreDuplicatesAsync(batch, ct);
            batch.Clear();
        }
    }

    if (batch.Count > 0) accepted += await repo.InsertIgnoreDuplicatesAsync(batch, ct);

    return new UploadSummary { Accepted = accepted, Rejected = rejected };
}
```

`ReadAllAsync` завершится, когда клиент сделает half-close. Если клиент оборвал соединение — бросит `IOException`/`OperationCanceledException`, уже вставленные батчи останутся (поэтому нужна идемпотентность).

### Клиент

```csharp
using var call = client.UploadTelemetry(deadline: DateTime.UtcNow.AddMinutes(2));

await foreach (var t in offlineBuffer.ReadPendingAsync(ct))
    await call.RequestStream.WriteAsync(t, ct);

await call.RequestStream.CompleteAsync();   // half-close — обязательно!
UploadSummary summary = await call;         // = await call.ResponseAsync

Console.WriteLine($"accepted={summary.Accepted}, rejected={summary.Rejected}");
await offlineBuffer.MarkUploadedAsync(...);
```

### Сервер завершил раньше клиента

Сервер может ответить/упасть до того, как клиент дописал (например, `PermissionDenied` на первом сообщении). Тогда очередной `WriteAsync` клиента бросит `RpcException` — реальная причина в `call.GetStatus()` / `await call`:

```csharp
try
{
    foreach (var t in items) await call.RequestStream.WriteAsync(t);
    await call.RequestStream.CompleteAsync();
}
catch (RpcException) { /* write failed — смотрим ответ ниже */ }
var result = await call; // бросит RpcException с настоящим статусом сервера
```

### Загрузка файла чанками

```proto
message FirmwareChunk {
  oneof part {
    FirmwareMeta meta = 1;   // первое сообщение: имя, размер, sha256
    bytes data = 2;          // далее чанки по 32 KB
  }
}
rpc UploadFirmware (stream FirmwareChunk) returns (FirmwareUploadResult);
```

```csharp
var buffer = ArrayPool<byte>.Shared.Rent(32 * 1024);
try
{
    int read;
    while ((read = await file.ReadAsync(buffer.AsMemory(0, 32 * 1024), ct)) > 0)
        await call.RequestStream.WriteAsync(new FirmwareChunk
        {
            Data = ByteString.CopyFrom(buffer, 0, read) // копия обязательна: буфер переиспользуется
        }, ct);
}
finally { ArrayPool<byte>.Shared.Return(buffer); }
```

Сервер считает SHA-256 инкрементально (`IncrementalHash`) и сверяет с `meta` в конце → `DataLoss` / `InvalidArgument` при несовпадении.

## Грабли

> [!warning] Забыли `CompleteAsync()`
> Сервер висит в `ReadAllAsync`, клиент висит в `await call` → deadlock до deadline. Самая частая ошибка в client streaming.

> [!warning] Ошибка одной записи роняет весь стрим
> `throw RpcException` на 10 001-й невалидной записи → клиент не знает, что из первых 10 000 сохранено. Невалидные записи — считать в `rejected` (или `repeated RejectedItem` в ответе), а статус ошибки — только для фатального.

> [!warning] Нет deadline
> Клиент «залип» с открытым стримом — сервер держит соединение и DB-транзакцию. Deadline на заливку + на сервере не держать транзакцию на весь стрим.

> [!warning] Транзакция на весь стрим
> Одна транзакция на 10 минут заливки = блокировки и раздутый лог. Батчи + идемпотентные вставки.

> [!warning] `UnsafeByteOperations.UnsafeWrap` с пулом
> Обёртка без копии над арендованным буфером → данные перезаписаны до отправки. Для пулов — только `CopyFrom`.

> [!tip] .NET-аналогия
> Client streaming ≈ Minimal API endpoint, читающий `Request.BodyReader` (`PipeReader`) по мере прихода, вместо `[FromBody]` с буферизацией всего тела.

## 💡 Архитектор-угол

- Для IoT-сценариев (как Fleet) альтернатива — MQTT/брокер. gRPC client streaming хорош, когда устройство мощное (Pi, не ESP32) и нужна синхронная сводка «что принято».
- Большие файлы через gRPC — нормально внутри периметра; для внешних клиентов чаще лучше presigned URL в S3/Blob + gRPC/REST для метаданных.
- Частичный успех — часть контракта: проектируйте ответ так, чтобы клиент мог решить, что повторять.

## Самопроверка

> [!question]- Что значит half-close и кто его делает?
> Клиент сообщает «я больше не пишу» (`CompleteAsync` → `END_STREAM` от клиента), но stream открыт для ответа сервера.

> [!question]- Почему повторная заливка после обрыва не должна задвоить данные и как это обеспечить?
> Потому что сервер мог сохранить часть батчей до обрыва. Уникальный ключ записи + insert-ignore, или `upload_id` с прогрессом.

> [!question]- Клиентский `WriteAsync` бросил `RpcException`. Где искать настоящую причину?
> В `await call` / `call.GetStatus()` — сервер уже завершил вызов со своим статусом.

> [!question]- Когда client streaming избыточен?
> Когда данные маленькие и есть сразу целиком: unary с `repeated` проще и ретраится встроенной политикой.

## Задание

- [ ] Реализовать `UploadTelemetry` с батчами по 500 и уникальным индексом `(robot_id, at)`.
- [ ] В `Fleet.Robot.Sim` накопить 20 000 записей «офлайн» и залить; затем повторить заливку — `accepted` должен быть 0.
- [ ] Специально не вызвать `CompleteAsync` и посмотреть на поведение с deadline 10 секунд.
- [ ] (Опционально) `UploadFirmware` с проверкой SHA-256.
