[[03 — Event Storming|← Урок 3]] · [[00 — Оглавление|Оглавление]] · Следующий: [[05 — Tactical patterns — aggregates, entities, value objects]]

# Урок 4 — Bounded contexts и context mapping

> [!summary] Коротко
> **Bounded context** — граница, внутри которой у модели одно значение и один владелец. **Context map** — карта, показывающая, как контексты зависят друг от друга и кто под кого подстраивается: Partnership, Shared Kernel, Customer–Supplier, Conformist, Anti-Corruption Layer, Open Host Service + Published Language, Separate Ways. Отношения на карте — это одновременно **технические** (кто чей контракт использует) и **организационные** (у кого есть власть менять контракт).

## Цель

Уметь провести границы контекстов по результатам Event Storming, нарисовать context map и выбрать паттерн интеграции для каждой связи осознанно.

## Термины

- **Bounded Context (BC)** — граница модели + языка + владения (одна команда).
- **Upstream / Downstream (U/D)** — кто влияет / кто зависит. Изменения текут вниз.
- **Partnership** — две команды синхронно развивают связь, падают и взлетают вместе.
- **Shared Kernel** — общий кусок модели (код/схема), который меняется только по согласию.
- **Customer–Supplier** — downstream-«заказчик» влияет на приоритеты upstream.
- **Conformist** — downstream принимает модель upstream как есть (нет власти/смысла переводить).
- **Anti-Corruption Layer (ACL)** — слой перевода, защищающий модель downstream.
- **Open Host Service (OHS)** — upstream публикует стабильный протокол для многих потребителей.
- **Published Language (PL)** — документированный формат обмена (JSON Schema, protobuf, событие v1).
- **Separate Ways** — интеграции нет, дублирование дешевле.

## Теория

### Как провести границы

Эвристики (в порядке силы):

1. **Язык**: одно слово — разные значения → разные контексты.
2. **Инварианты**: правила, которые должны соблюдаться *атомарно*, — внутри одного контекста.
3. **Владение**: один контекст — одна команда (обратное не обязательно: команда может владеть несколькими).
4. **Скорость изменений**: часто меняемое отделить от стабильного.
5. **Pivotal events** с асинхронностью — естественные швы.

Антиэвристика: **не режь по сущностям** («контекст Product», «контекст Customer»). Режь по бизнес-способностям: «каталог», «ценообразование», «склад» — у каждого свой `Product`.

### Context map Shop

```mermaid
flowchart LR
    subgraph Shop[Shop — модульный монолит]
      O[Orders<br/>core]
      I[Inventory<br/>supporting]
      P[Payments<br/>generic-адаптер]
      N[Notifications<br/>generic-адаптер]
    end
    STRIPE[(Stripe)]
    SES[(Amazon SES)]
    ERP[(ERP поставщика)]

    O -- "Customer/Supplier<br/>O = D, I = U<br/>OHS: IInventoryModule" --- I
    O -- "U → D: OrderSubmitted, OrderConfirmed<br/>Published Language" --- N
    O -- "Customer/Supplier" --- P
    P -- "ACL" --> STRIPE
    N -- "Conformist" --> SES
    I -- "ACL + синхронизация остатков" --> ERP
```

### Паттерны: когда какой

| Паттерн | Когда уместен | Цена / риск |
|---|---|---|
| **Partnership** | Две команды, общая цель, частые совместные релизы | Связанность команд; плохо масштабируется |
| **Shared Kernel** | Маленький стабильный общий кусок (Money, ID-типы) у близких команд | Любое изменение — согласование; растёт и превращается в монолит |
| **Customer–Supplier** | Upstream готов учитывать потребности downstream | Нужен процесс (приоритизация, контрактные тесты) |
| **Conformist** | Upstream большой и не будет меняться (SaaS, госAPI), модель приемлема | Чужая модель в твоём коде |
| **ACL** | Модель upstream плохая/чужая, а твоя — core | Код перевода, поддержка маппингов |
| **OHS + PL** | Upstream с многими потребителями | Версионирование, обратная совместимость |
| **Separate Ways** | Интеграция дороже дублирования | Дублирование данных/логики |
| **Big Ball of Mud** | Legacy без границ — отметить честно и обнести ACL | — |

### ACL в деталях

ACL — это не «маппер DTO». Он защищает **язык и инварианты**: в Stripe есть `PaymentIntent` со статусами `requires_action`, `processing`, `succeeded`; в твоём Payments-контексте — `Payment` с `Authorized / Captured / Failed / Refunded`. ACL переводит статусы, валюты (Stripe хранит суммы в минорных единицах), ошибки и идемпотентность, чтобы ни одно слово Stripe не попало в модель.

### Ловушка `Shared.Contracts`

В [[pet project How to learn microservices|пет-проекте]] есть проект `Shared.Contracts` — общие сообщения для всех сервисов. Это **Shared Kernel** под видом Published Language. Пока сообщений 10 — нормально. Когда 200 и каждый сервис ссылается на всё — любой рефакторинг требует пересборки всех. Правильнее: **у каждого контекста свой `*.Contracts`** (его OHS/PL), downstream ссылается только на контракты upstream'ов, от которых зависит. Именно так и будет устроен Shop.

## Практика

ACL к Stripe в модуле Payments (⚠️ Stripe.net API сокращён до сути, сверяй с документацией):

```csharp
namespace Shop.Modules.Payments.Infrastructure.Stripe;

// Порт в модели Payments — на языке Payments
internal interface IPaymentGateway
{
    Task<GatewayResult> AuthorizeAsync(PaymentId id, Money amount, CancellationToken ct);
}

internal sealed record GatewayResult(PaymentOutcome Outcome, string? ProviderReference, string? FailureReason);

internal enum PaymentOutcome { Authorized, RequiresCustomerAction, Declined, ProviderUnavailable }

// ACL: единственное место, где живут слова Stripe
internal sealed class StripePaymentGateway(PaymentIntentService intents) : IPaymentGateway
{
    public async Task<GatewayResult> AuthorizeAsync(PaymentId id, Money amount, CancellationToken ct)
    {
        try
        {
            var intent = await intents.CreateAsync(new PaymentIntentCreateOptions
            {
                Amount = amount.ToMinorUnits(),            // Stripe хочет центы
                Currency = amount.Currency.Code.ToLowerInvariant(),
                CaptureMethod = "manual",
                Metadata = new() { ["payment_id"] = id.Value.ToString() },
            }, new RequestOptions { IdempotencyKey = $"authorize-{id.Value}" }, ct);

            return intent.Status switch
            {
                "requires_capture" => new(PaymentOutcome.Authorized, intent.Id, null),
                "requires_action"  => new(PaymentOutcome.RequiresCustomerAction, intent.Id, null),
                _                  => new(PaymentOutcome.Declined, intent.Id, intent.Status),
            };
        }
        catch (StripeException ex) when (ex.StripeError?.Type == "card_error")
        {
            return new(PaymentOutcome.Declined, null, ex.StripeError.DeclineCode);
        }
        catch (StripeException)
        {
            return new(PaymentOutcome.ProviderUnavailable, null, "stripe_unavailable");
        }
    }
}
```

Обрати внимание: `IdempotencyKey` выведен из ID нашего платежа — retry безопасен (см. [[Idempotency]]).

Context map как код — опционально, инструмент **Context Mapper** (DSL CML) рисует карты из текста:

```text
ContextMap ShopMap {
  contains Orders, Inventory, Payments, Notifications
  Orders [D,C] <- [U,S,OHS] Inventory
  Orders [U,OHS,PL] -> [D] Notifications
  Payments [D,ACL] <- [U] Stripe
}
```
⚠️ синтаксис CML дан по памяти — сверяй с contextmapper.org.

## Грабли

> [!warning] Контекст = таблица/сущность
> «Контекст Customer», «контекст Product» — это CRUD-сервисы-сущности, которые потом все дёргают синхронно. Режь по способностям.

> [!warning] Shared Kernel разрастается
> Начинали с `Money` и `Email`, через год там `OrderDto`, `ProductDto` и хелперы. Ограничь его правилом (только value objects без бизнес-логики) и проверяй тестом архитектуры.

> [!warning] Conformist по умолчанию
> Модель внешней CRM без перевода в core-контексте — и через год твой домен говорит на языке Salesforce. Для core — всегда ACL.

> [!warning] Карта без организационного слоя
> U/D — это ещё и власть. Если upstream — другая компания/команда, которая не берёт твои запросы, «Customer–Supplier» на карте — самообман; это Conformist или ACL.

## 💡 Архитектор-угол

Context map — один из немногих артефактов, который **понятен и CTO, и разработчику**. Держи его на одной странице в `docs/architecture/context-map.md` (mermaid) и обновляй при каждом новом внешнем API. На код-ревью задавай вопрос «через какой паттерн с картой идёт эта новая зависимость?» — это ловит протекание чужих моделей раньше, чем оно станет архитектурой. Закон Конвея работает в обе стороны: если две команды постоянно в Partnership, может быть, это один контекст, или им нужен один владелец.

## Самопроверка

> [!question]- Чем ACL отличается от Conformist?
> Conformist принимает модель upstream как есть; ACL переводит её в свою модель, защищая язык и инварианты. ACL дороже, но обязателен, если downstream — core.

> [!question]- Когда Shared Kernel оправдан?
> Маленький, стабильный, без бизнес-логики кусок (Money, strongly-typed IDs) у близких команд, меняющийся по согласию. Всё большее — риск монолита.

> [!question]- Почему общий `Shared.Contracts` на все сервисы — проблема?
> Это Shared Kernel всех со всеми: любое изменение затрагивает всех, нет явного владельца контракта. Лучше `*.Contracts` на контекст (OHS/PL).

> [!question]- Какие эвристики сильнее всего указывают на границу контекста?
> Смена языка, атомарные инварианты (что должно быть внутри), владение командой, скорость изменений, pivotal events с асинхронностью.

> [!question]- Что значит upstream/downstream?
> Upstream влияет на downstream: его изменения распространяются вниз. Downstream зависит от модели/контракта upstream.

## Задание

- [ ] Нарисуй context map Shop (mermaid) в `docs/architecture/context-map.md`: 4 модуля + Stripe + SES + (выдуманный) ERP; для каждой связи — паттерн и U/D.
- [ ] Для связи Payments → Stripe напиши ACL-интерфейс `IPaymentGateway` и fake-реализацию (Stripe подключим позже или никогда — это generic).
- [ ] Реши и запиши: будет ли Shared Kernel в Shop и что в нём разрешено (подсказка: `Money`, strongly-typed IDs, `IDomainEvent`).
