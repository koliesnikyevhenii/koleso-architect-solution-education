[[07 — Exponential Backoff и Retry Jitter для HTTP|← Урок 7]] · [[00 — Оглавление|Оглавление]] · Следующий: [[09 — Circuit Breaker для HTTP]]

# Урок 8 — Idempotency в HTTP

> [!summary] Коротко
> Retry и hedging **отправляют запрос повторно**, иногда — когда первый уже выполнился на сервере. Безопасно это только для **идемпотентных** операций. HTTP-семантика (RFC 9110) задаёт идемпотентность методов (`GET`, `PUT`, `DELETE` — да; `POST`, `PATCH` — нет), а для небезопасных операций есть приём **`Idempotency-Key`**: клиент генерирует ключ один раз на логическую операцию, сервер запоминает результат по ключу и на повтор возвращает тот же ответ.

## Цель

Уметь определить, можно ли повторять конкретный вызов, и сделать POST безопасным для повтора — и со стороны клиента, и со стороны сервера на ASP.NET Core.

## Термины

- **Safe method** — не меняет состояние: `GET`, `HEAD`, `OPTIONS`, `TRACE`.
- **Idempotent method** — N одинаковых запросов = эффект одного: safe + `PUT`, `DELETE`.
- **`Idempotency-Key`** — заголовок из IETF draft *The Idempotency-Key HTTP Header Field* (httpapi WG) ⚠️ статус драфта уточни; де-факто стандарт Stripe, Adyen, PayPal.
- **Idempotency store** — хранилище «ключ → статус/ответ» на сервере.
- **Conditional request** — `If-Match` + `ETag`: изменение только если версия не поменялась (защита от lost update при повторе `PUT`/`PATCH`).
- Паттерн целиком — в заметке [[Idempotency]] и [[microservices architecture/Distributed Systems Resilience — курс/05 — Idempotency для безопасного retry|уроке 5 соседнего курса]].

## Теория

### Методы по RFC 9110

| Метод | Safe | Idempotent | Retry «из коробки» |
|---|---|---|---|
| `GET`, `HEAD`, `OPTIONS` | ✅ | ✅ | ✅ |
| `PUT` | ❌ | ✅ | ✅ (если сервер реально реализует как «заменить») |
| `DELETE` | ❌ | ✅ | ✅ (второй ответ может быть 404 — обработай как успех) |
| `POST` | ❌ | ❌ | ❌ без `Idempotency-Key` |
| `PATCH` | ❌ | ❌ | ❌ (кроме JSON Merge Patch с абсолютными значениями + `If-Match`) |

> [!warning] Семантика метода — это обещание, а не факт
> `GET /orders/confirm?id=5`, который подтверждает заказ, или `PUT`, который инкрементирует счётчик, — нарушают RFC. Retry по методу их сломает. Проверяй реальное поведение партнёра.

### Протокол `Idempotency-Key`

```mermaid
sequenceDiagram
    participant C as ShopApi
    participant P as PaymentApi
    participant S as Idempotency store
    C->>P: POST /payments<br/>Idempotency-Key: 7c1e…
    P->>S: TryInsert(7c1e…, "processing", hash(body))
    S-->>P: ok (новый)
    P->>P: списать деньги
    P->>S: Save(7c1e…, 201, body)
    P--xC: ответ потерян (таймаут)
    C->>P: retry: POST /payments<br/>Idempotency-Key: 7c1e…
    P->>S: TryInsert(7c1e…)
    S-->>P: exists: completed, 201, body
    P-->>C: 201 (тот же ответ, без второго списания)
```

Правила сервера:
- ключ уникален **в рамках клиента** (tenant / API key) — храни пару;
- запрос с тем же ключом, но **другим телом** → `422` (или `400`);
- запрос с ключом, который ещё **в обработке** → `409 Conflict` (клиент повторит позже);
- срок хранения ключа ≥ максимального окна повторов (обычно 24 ч);
- ответ сохраняется вместе с бизнес-изменением **в одной транзакции** — иначе гонка.

Правила клиента:
- ключ генерируется **один раз на логическую операцию**, до первой попытки, и переиспользуется во всех повторах (и в hedging);
- ключ кладётся в `ResilienceContext` / в `HttpRequestMessage`, **не** генерируется внутри handler'а на каждую попытку;
- при повторе через очередь/outbox ключ — это id сообщения.

## Практика (C#)

### Клиент

```csharp
public sealed class PaymentClient(HttpClient http)
{
    public async Task<PaymentResult> PayAsync(PaymentRequest req, CancellationToken ct)
    {
        using var msg = new HttpRequestMessage(HttpMethod.Post, "payments")
        {
            Content = JsonContent.Create(req),
        };
        // ключ = id логической операции, стабилен при повторах
        msg.Headers.Add("Idempotency-Key", req.OperationId.ToString());
        using var resp = await http.SendAsync(msg, ct);
        resp.EnsureSuccessStatusCode();
        return (await resp.Content.ReadFromJsonAsync<PaymentResult>(ct))!;
    }
}

// Разрешаем retry POST только этому клиенту и только с ключом
.AddStandardResilienceHandler(o =>
{
    o.Retry.ShouldHandle = args =>
    {
        // запрос берём из контекста: при исключении Outcome.Result == null
        var request = args.Context.GetRequestMessage(); // ⚠️ extension из M.E.Http.Resilience — сверь имя
        var retryable = request is not null &&
            (request.Method == HttpMethod.Get || request.Headers.Contains("Idempotency-Key"));
        return ValueTask.FromResult(retryable && HttpClientResiliencePredicates.IsTransient(args.Outcome));
    };
});
```

### Сервер (Minimal API, EF Core, упрощённо)

```csharp
app.MapPost("/payments", async (
    [FromHeader(Name = "Idempotency-Key")] Guid? key,
    PaymentRequest req, AppDb db, CancellationToken ct) =>
{
    if (key is null) return Results.BadRequest("Idempotency-Key required");
    var hash = Convert.ToHexString(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(req)));

    var existing = await db.IdempotencyKeys.FindAsync([key.Value], ct);
    if (existing is not null)
        return existing.RequestHash != hash ? Results.UnprocessableEntity()
             : existing.Status == "processing" ? Results.Conflict()
             : Results.Content(existing.ResponseBody, "application/json", statusCode: existing.StatusCode);

    await using var tx = await db.Database.BeginTransactionAsync(ct);
    db.IdempotencyKeys.Add(new() { Key = key.Value, RequestHash = hash, Status = "processing" });
    await db.SaveChangesAsync(ct);                 // PK-конфликт = параллельный дубль → 409

    var payment = Payment.Create(req);
    db.Payments.Add(payment);
    var body = JsonSerializer.Serialize(new { payment.Id });
    var entry = await db.IdempotencyKeys.FindAsync([key.Value], ct);
    entry!.Status = "completed"; entry.StatusCode = 201; entry.ResponseBody = body;
    await db.SaveChangesAsync(ct);
    await tx.CommitAsync(ct);

    return Results.Content(body, "application/json", statusCode: 201);
});
```

Для проде — вынести в endpoint filter / middleware и чистить старые ключи фоновой задачей ([[TickerQ]] / Hangfire).

## Грабли

> [!warning] Ключ генерируется внутри retry
> `DelegatingHandler`, который добавляет `Guid.NewGuid()` в каждый запрос, стоящий **внутри** retry, даёт каждой попытке новый ключ — защита не работает. Ключ создаётся вызывающим кодом.

> [!warning] Хранить ключ отдельно от бизнес-данных
> Ключ в Redis, платёж в SQL: упали между ними → дубль или «вечный processing». Либо одна транзакция, либо [[Transactional Outbox]].

> [!warning] Hedging = параллельные дубли
> Hedging шлёт запрос **одновременно** с первым — сервер должен корректно обрабатывать гонку двух запросов с одним ключом (уникальный индекс → 409).

## 💡 Lead-угол

При проектировании API для партнёров: **каждый POST, создающий ресурс или двигающий деньги, принимает `Idempotency-Key`**, и это записано в OpenAPI (header parameter + ответы 409/422). Для потребляемых API — в ADR интеграции отметить, поддерживает ли партнёр ключ; если нет — retry POST запрещён, остаются reconciliation и outbox.

## Самопроверка

> [!question]- Какие HTTP-методы идемпотентны по RFC 9110?
> GET, HEAD, OPTIONS, TRACE (safe) + PUT и DELETE.

> [!question]- Где должен генерироваться `Idempotency-Key`?
> В вызывающем коде, один раз на логическую операцию, до первой попытки — и переиспользоваться во всех повторах.

> [!question]- Что вернуть, если тот же ключ пришёл с другим телом?
> 422 Unprocessable Entity (или 400) — это ошибка клиента.

> [!question]- Почему attempt timeout опасен для POST без ключа?
> Сервер мог выполнить операцию, но ответ не успел — повтор создаст дубль.

## Задание

- [ ] Добавить в PartnerApi `POST /items` с `Idempotency-Key` и `?delayMs=3000`; клиенту дать attempt timeout 1 с и retry — убедиться, что создаётся один item.
- [ ] Отправить два параллельных запроса с одним ключом — получить 409 для одного.
- [ ] Выписать, какие POST-интеграции в текущем проекте ретраятся без ключа.
