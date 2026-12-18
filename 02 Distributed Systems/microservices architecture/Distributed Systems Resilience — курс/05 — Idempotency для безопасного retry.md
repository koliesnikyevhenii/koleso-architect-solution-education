[[04 — Exponential Backoff и Jitter|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Circuit Breaker]]

# Урок 5 — Idempotency для безопасного retry

> [!summary] Коротко
> Retry и hedging безопасны только для **идемпотентных** операций: повтор не должен давать второй бизнес-эффект. HTTP-методы `GET/PUT/DELETE` идемпотентны по спецификации, `POST/PATCH` — нет. Чтобы ретраить `POST /payments`, клиент передаёт **idempotency key**, а сервер атомарно запоминает «ключ → результат». Базовая теория — в заметке [[Idempotency]]; здесь — связь с resilience-стратегиями.

## Цель

Понимать, какие вызовы можно отдавать retry/hedging, а какие — нет, и уметь сделать неидемпотентный endpoint безопасным для повтора.

## Термины

- **Safe method** — не меняет состояние (`GET`, `HEAD`, `OPTIONS`).
- **Idempotent method** — повтор даёт тот же эффект (`GET`, `PUT`, `DELETE` + safe), RFC 9110.
- **Idempotency key** — уникальный ключ логической операции от клиента (заголовок `Idempotency-Key`, IETF draft *The Idempotency-Key HTTP Header Field*).
- **Request fingerprint** — хэш тела запроса: тот же ключ с другим телом = конфликт.
- **Exactly-once effect** — «ровно один эффект» = at-least-once доставка + идемпотентная обработка.

## Теория

### Почему без идемпотентности retry опасен

```mermaid
sequenceDiagram
    participant O as OrderApi
    participant P as PaymentApi
    O->>P: POST /payments (100 €)
    P->>P: списали 100 €
    P--xO: ответ потерян / timeout
    Note over O: результат неизвестен → retry
    O->>P: POST /payments (100 €)
    P->>P: списали ещё 100 € ❌
```

### Матрица «стратегия × операция»

| Операция | Retry | Hedging | Fallback |
|---|---|---|---|
| `GET` чтение | ✅ | ✅ | ✅ кэш |
| `PUT` полной заменой | ✅ | ⚠️ гонки версий — нужен ETag/`If-Match` | — |
| `DELETE` | ✅ (второй раз 404 — считать успехом) | ⚠️ | — |
| `POST` без ключа | ❌ | ❌ | ❌ |
| `POST` с idempotency key | ✅ | ⚠️ только если сервер корректно обрабатывает **параллельные** запросы с одним ключом | — |
| Отправка email/SMS | ❌ без dedup на стороне провайдера | ❌ | — |

### Как сервер обрабатывает ключ

| Ситуация | Ответ |
|---|---|
| Новый ключ | Атомарно зарегистрировать (уникальный индекс), выполнить, сохранить результат |
| Тот же ключ, тот же fingerprint, завершён | Вернуть **сохранённый** ответ |
| Тот же ключ, ещё выполняется | `409 Conflict` (или ждать) — клиент повторит позже |
| Тот же ключ, другой fingerprint | `422` — ошибка клиента |

Ключ генерируется **один раз на бизнес-операцию** (например, при создании заказа) и переиспользуется во всех retry — не на каждую попытку!

## Практика (C#)

Клиент — ключ через `DelegatingHandler`, одинаковый для всех попыток:

```csharp
// ключ задаётся вызывающим кодом через HttpRequestOptions
public static class Idem
{
    public static readonly HttpRequestOptionsKey<string> Key = new("idempotency-key");
}

sealed class IdempotencyKeyHandler : DelegatingHandler
{
    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage req, CancellationToken ct)
    {
        if (req.Options.TryGetValue(Idem.Key, out var key))
            req.Headers.TryAddWithoutValidation("Idempotency-Key", key);
        return base.SendAsync(req, ct);
    }
}

// вызов: ключ = id заказа + тип операции, НЕ Guid на попытку
var msg = new HttpRequestMessage(HttpMethod.Post, "/payments") { Content = JsonContent.Create(cmd) };
msg.Options.Set(Idem.Key, $"order-{orderId}-pay");
```

> [!warning] `HttpRequestMessage` нельзя отправить дважды
> Retry, обёрнутый **вокруг** `SendAsync` с одним и тем же `HttpRequestMessage`, упадёт с `InvalidOperationException`. Resilience handler из `Microsoft.Extensions.Http.Resilience` клонирует запрос сам; в ручном Polly-коде создавай сообщение **внутри** колбэка.

Сервер — таблица ключей с уникальным индексом (EF Core):

```csharp
public sealed class IdempotencyRecord
{
    public required string Key { get; init; }          // PK: (Scope, Key)
    public required string Scope { get; init; }        // tenant/операция
    public required string Fingerprint { get; init; }
    public int? StatusCode { get; set; }
    public string? ResponseBody { get; set; }
    public DateTimeOffset CreatedAt { get; init; }
}

app.MapPost("/payments", async (PaymentCmd cmd, [FromHeader(Name = "Idempotency-Key")] string key,
                                PaymentsDb db, CancellationToken ct) =>
{
    var fp = Convert.ToHexString(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(cmd)));
    db.Idempotency.Add(new() { Scope = "payments", Key = key, Fingerprint = fp, CreatedAt = DateTimeOffset.UtcNow });
    try { await db.SaveChangesAsync(ct); }                       // гонку решает уникальный индекс
    catch (DbUpdateException)
    {
        var rec = await db.Idempotency.AsNoTracking().SingleAsync(x => x.Scope == "payments" && x.Key == key, ct);
        if (rec.Fingerprint != fp) return Results.UnprocessableEntity("Key reused with different body");
        return rec.StatusCode is null
            ? Results.Conflict("In progress")
            : Results.Content(rec.ResponseBody!, "application/json", statusCode: rec.StatusCode);
    }
    // ... выполнить платёж, в той же транзакции сохранить StatusCode/ResponseBody
    return Results.Ok();
});
```

Полный разбор (inbox для сообщений, TTL ключей, outbox) — в [[Idempotency]] и [[Transactional Outbox]].

## Грабли

> [!warning] Ключ на попытку
> `Guid.NewGuid()` внутри retry-колбэка — ключ каждый раз новый, защиты ноль.

> [!warning] Внешние побочные эффекты
> Идемпотентна запись в БД, но не письмо клиенту. Побочные эффекты — через outbox и проверку «уже отправлено».

> [!warning] Короткий TTL ключей
> Если ключи хранятся 1 час, а клиентские повторы (или повтор из DLQ) возможны через сутки — дубль пройдёт.

## 💡 Архитектор-угол

Сделай идемпотентность **свойством контракта API**: в OpenAPI для каждого `POST` с побочным эффектом — обязательный заголовок `Idempotency-Key`, описанное поведение при повторе и TTL. Тогда платформа может включить retry/hedging безопасно и централизованно, а не по договорённости в чате.

## Самопроверка

> [!question]- Почему timeout не значит «операция не выполнилась»?
> Сервер мог выполнить операцию, а потерялся ответ. Клиент не знает исхода — поэтому повтор должен быть безопасным.

> [!question]- Где генерировать idempotency key?
> Один раз на логическую бизнес-операцию, у инициатора (часто — детерминированно из id сущности + тип операции), и передавать во все повторы.

> [!question]- Чем hedging требовательнее к идемпотентности, чем retry?
> Retry посылает повтор после завершения/провала попытки; hedging — **параллельно**, пока первая ещё идёт. Сервер должен корректно обрабатывать два одновременных запроса с одним ключом (уникальный индекс, статус «в процессе»).

> [!question]- Что вернуть, если тот же ключ пришёл с другим телом?
> Ошибку клиента (422/400): это не повтор, а неправильное переиспользование ключа.

## Задание

- [ ] Добавить в PaymentApi таблицу idempotency (SQLite/PostgreSQL) и обработку ключа.
- [ ] В OrderApi включить retry на `POST /payments` с ключом. Под `?fail=0.3` проверить: число успешных платежей == числу заказов.
- [ ] Специально сломать (ключ на попытку) и увидеть дубли.
