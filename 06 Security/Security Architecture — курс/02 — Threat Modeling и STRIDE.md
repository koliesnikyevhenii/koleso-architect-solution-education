[[01 — Security как quality attribute|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — OWASP Top 10 и API Security Top 10 для ASP.NET Core]]

# Урок 2 — Threat Modeling и STRIDE

> [!summary] Коротко
> Threat modeling — структурированный ответ на четыре вопроса Адама Шостака: **что мы строим? что может пойти не так? что мы с этим сделаем? хорошо ли мы справились?** Рисуем DFD, отмечаем **trust boundaries**, проходим каждый элемент по **STRIDE** и превращаем найденные угрозы в задачи и требования. Это главный инструмент архитектора: пентест находит баги в готовом, threat model — в замысле.

## Цель

Уметь за 1–2 часа построить threat model для типичной системы агентства, провести сессию с командой и выдать список угроз с mitigation и владельцами.

## Термины

- **DFD (Data Flow Diagram)** — элементы: *external entity* (пользователь, внешний API), *process* (наш сервис), *data store* (БД, blob, индекс), *data flow* (стрелка).
- **Trust boundary** — граница, где меняется уровень доверия: интернет → наш API, API → LLM-провайдер, backoffice → публичный сайт.
- **STRIDE** — Spoofing, Tampering, Repudiation, Information disclosure, Denial of service, Elevation of privilege.
- **STRIDE-per-element** — какие категории применимы к какому типу элемента.
- **Mitigation** — контрмера; **residual risk** — что остаётся после неё.
- **Attack tree** — альтернативный метод: дерево «цель атакующего → способы».
- **LINDDUN** — аналог STRIDE для privacy-угроз (урок 9).

## Теория

### Четыре вопроса и когда их задавать

Threat model — не документ «на полку», а **живой артефакт**: создаётся на discovery/архитектуре, обновляется при каждом значимом изменении (новая интеграция, новый тип данных, AI-фича) и после пентеста (уроки 11–12). Размер: для фичи — 30 минут у доски, для системы — 2–3 часа с командой.

### STRIDE: угроза ↔ нарушаемое свойство

| Категория | Нарушает | Пример в Agency Portal | Типичные mitigation |
|---|---|---|---|
| **S**poofing | Authenticity | Подделка JWT, украденная cookie, вызов webhook от «платёжки» без подписи | OIDC, проверка подписи/aud/iss, HMAC на webhooks, mTLS |
| **T**ampering | Integrity | Изменение цены в запросе, подмена файла в Blob, prompt injection, меняющий параметры tool | Серверная валидация, подписи, неизменяемые хранилища, allowlist параметров tool |
| **R**epudiation | Non-repudiation | Редактор отрицает публикацию; нет следа, кто изменил статус заказа | Audit log с identity, append-only, синхронизированное время |
| **I**nformation disclosure | Confidentiality | IDOR, stack trace, RAG отдаёт приватный контент, PII в логах | Авторизация ресурса, фильтрация в retrieval, маскирование |
| **D**enial of service | Availability | Флуд логина, огромный upload, «денежный DoS» на LLM | Rate limiting, лимиты размеров, квоты токенов, бюджеты |
| **E**levation of privilege | Authorization | Член получает доступ к backoffice; LLM вызывает tool с правами сервиса вместо прав пользователя | Политики, least privilege, on-behalf-of токены, human-in-the-loop |

### STRIDE-per-element

| Элемент | S | T | R | I | D | E |
|---|---|---|---|---|---|---|
| External entity | ✓ | | ✓ | | | |
| Process | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Data store | | ✓ | ✓* | ✓ | ✓ | |
| Data flow | | ✓ | | ✓ | ✓ | |

\* repudiation для хранилища — если это audit log.

### DFD системы Agency Portal (уровень 1)

```mermaid
flowchart LR
    subgraph Internet[Интернет — недоверенная зона]
      U[Член клуба<br/>браузер]
      ED[Редактор<br/>браузер]
    end
    subgraph App[Azure App Service — зона приложения]
      W[Umbraco site<br/>+ BFF]
      API[Portal API]
      CH[AI chat service]
    end
    subgraph Data[Зона данных — private endpoints]
      SQL[(Azure SQL)]
      BL[(Blob media)]
      IDX[(Search index<br/>RAG)]
      KV[(Key Vault)]
    end
    LLM[LLM provider<br/>Anthropic / Bedrock]
    U -- HTTPS cookie --> W
    ED -- HTTPS backoffice --> W
    W -- token on-behalf-of --> API
    W -- сообщение --> CH
    CH -- prompt + контекст --> LLM
    CH -- tool call от имени пользователя --> API
    CH -- поиск --> IDX
    API --> SQL
    W --> SQL
    W --> BL
    App -. managed identity .-> KV
```

Trust boundaries на этой схеме: интернет ↔ App Service; App Service ↔ зона данных; **AI chat ↔ LLM** (данные уходят третьей стороне, ответ — недоверенный ввод); **LLM-ответ ↔ вызов tool** (самая новая и самая недооценённая граница — подробно в [[Этап 3 — MCP-трек (.NET Lead)]], дни 13–14).

### Инструменты

- **Microsoft Threat Modeling Tool** — бесплатный, Windows, шаблоны для Azure, автогенерация угроз по STRIDE-per-element. Хорош для формального отчёта клиенту; минус — тяжёлый, файлы `.tm7` плохо живут в git.
- **OWASP Threat Dragon** — open source, веб/десктоп, модели в JSON (удобно хранить в репо и ревьюить в PR), поддерживает STRIDE и LINDDUN.
- **Threat modeling as code** — `pytm` и аналоги: модель в коде, DFD и отчёт генерируются. Для агентства обычно избыточно.
- **Доска + mermaid в репо** — честно, чаще всего этого достаточно. Важны вопросы, а не инструмент.

## Практика

Шаблон `docs/security/threat-model.md`:

```markdown
# Threat model — Agency Portal (v0.3, 2026-12-18)
Scope: публичный сайт, кабинет члена, Portal API, AI chat. Вне scope: backoffice-плагины третьих сторон.
DFD: см. diagram ниже (mermaid). Trust boundaries: TB1 Интернет→App, TB2 App→Data, TB3 Chat→LLM, TB4 LLM→Tool.

| ID | Элемент | STRIDE | Угроза | Likelihood/Impact | Mitigation | Статус | Owner |
|---|---|---|---|---|---|---|---|
| T-01 | Portal API /orders/{id} | I | IDOR: чужой заказ по id | H/H | Проверка OwnerId + GUID + тест | Done | BE lead |
| T-02 | AI chat → tool "order status" | E | Prompt injection заставляет вызвать tool для чужого заказа | M/H | Tool получает user-токен, а не сервисный; API проверяет владельца | In progress | AI dev |
| T-03 | Chat → LLM | I | PII членов уходит провайдеру | H/M | Маскирование, DPA с провайдером, no-training режим ⚠️ | Open | Architect |
| T-04 | Webhook платёжки | S | Поддельный callback «оплачено» | M/H | HMAC-подпись + timestamp + idempotency | Done | BE lead |
```

Mitigation в коде для T-04 (spoofing webhook):

```csharp
app.MapPost("/webhooks/payments", async (HttpRequest req, IOptions<WebhookOptions> opt, TimeProvider clock) =>
{
    using var reader = new StreamReader(req.Body);
    var body = await reader.ReadToEndAsync();
    var ts = req.Headers["X-Timestamp"].ToString();
    var sig = req.Headers["X-Signature"].ToString();

    if (!long.TryParse(ts, out var unix) ||
        Math.Abs(clock.GetUtcNow().ToUnixTimeSeconds() - unix) > 300)
        return Results.Unauthorized();                       // защита от replay

    var key = Convert.FromBase64String(opt.Value.Secret);
    var expected = HMACSHA256.HashData(key, Encoding.UTF8.GetBytes($"{ts}.{body}"));
    if (!CryptographicOperations.FixedTimeEquals(expected, Convert.FromHexString(sig)))
        return Results.Unauthorized();                       // constant-time compare

    // дальше — idempotent обработка по event id
    return Results.Ok();
}).AllowAnonymous();
```

## Грабли

> [!warning] Threat model как разовый документ
> Модель, сделанная на старте и не обновлённая после добавления AI-чата, вредна — создаёт ложное чувство покрытия. Привяжи обновление к Definition of Done для архитектурных изменений.

> [!warning] Слишком детальный DFD
> 40 процессов на диаграмме — сессия утонет. Уровень 1: 5–10 элементов. Детализируй только там, где пересекаются trust boundaries.

> [!warning] Угрозы без владельца и статуса
> Таблица из 60 угроз без owner — это список тревог, а не план. Каждая строка: mitigation, owner, статус, либо явный accept.

> [!warning] LLM внутри trust boundary
> Частая ошибка — рисовать LLM как «наш процесс». Ответ модели — **недоверенный ввод**, как текст из формы: она может быть подвергнута prompt injection через документы в RAG.

## 💡 Архитектор-угол

Threat model — лучший артефакт для разговора с клиентом и с пентестерами. Отдай его пентест-команде до теста: они потратят время на реальные риски, а не на поиск `X-Powered-By`. На собеседовании на архитектора просьба «смоделируй угрозы для X» — стандартная; умение за 10 минут нарисовать DFD с trust boundaries и пройти STRIDE выделяет сильно.

## Самопроверка

> [!question]- Какие четыре вопроса threat modeling?
> Что строим? Что может пойти не так? Что с этим делаем? Хорошо ли справились?

> [!question]- Какие категории STRIDE применимы к data flow?
> Tampering, Information disclosure, Denial of service.

> [!question]- Почему граница «LLM → tool» отдельная trust boundary?
> Решение о вызове tool и его параметры формирует модель, на которую можно повлиять через недоверенный контент (indirect prompt injection). Значит, вызов надо проверять так же, как запрос от анонимного клиента: права пользователя, allowlist, подтверждение для опасных действий.

> [!question]- Чем Threat Dragon удобнее MS Threat Modeling Tool для команды?
> Модель в JSON живёт в git, ревьюится в PR, кроссплатформенна; MS TMT — Windows-only, бинарный `.tm7`, зато богатые шаблоны Azure и отчёт.

> [!question]- Какая угроза STRIDE закрывается audit log?
> Repudiation.

## Задание

- [ ] Нарисуй DFD уровня 1 для Agency Portal (mermaid или Threat Dragon) с 4 trust boundaries.
- [ ] Пройди STRIDE-per-element и найди минимум 15 угроз; не меньше 4 — на AI-часть.
- [ ] Заполни таблицу в `docs/security/threat-model.md` с likelihood/impact, mitigation и owner.
- [ ] Реализуй HMAC-проверку webhook из практики в Portal API.
