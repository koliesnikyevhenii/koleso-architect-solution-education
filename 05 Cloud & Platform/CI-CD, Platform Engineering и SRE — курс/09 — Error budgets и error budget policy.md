[[08 — SLI и SLO workshop|← Урок 8]] · [[00 — Оглавление|Оглавление]] · Следующий: [[10 — Incident management — роли, коммуникация, on-call]]

# Урок 9 — Error budgets и error budget policy

> [!summary] Коротко
> **Error budget** = `1 − SLO`: при SLO 99.5% за 28 дней ты **имеешь право** на 0.5% плохих запросов. Бюджет превращает надёжность из спора («вы ломаете прод» vs «вы тормозите фичи») в бухгалтерию: пока бюджет есть — выпускаем быстро и рискуем; кончился — тормозим и чиним. Чтобы это работало, нужны две вещи: **алерты по скорости расхода (burn rate)** вместо алертов по порогам и **письменная policy**, подписанная продуктом и инженерией.

## Цель

Уметь посчитать бюджет, настроить multi-window multi-burn-rate алерты (по Google SRE Workbook) и написать error budget policy, которую реально будут соблюдать.

## Термины

- **Error budget** — допустимое число плохих событий за окно SLO.
- **Burn rate** — во сколько раз быстрее «ровного» расходуется бюджет. Burn rate 1 = бюджет кончится ровно в конце окна.
- **Budget consumed** — какая доля бюджета уже потрачена в текущем окне.
- **Multi-window alert** — условие проверяется на длинном окне (значимость) **и** коротком (ещё продолжается).
- **Page vs ticket** — алерт будит человека / создаёт задачу на рабочее время.
- **Error budget policy** — документ: что делаем при каком расходе бюджета.
- **Silver bullets** — лимитированное число «исключений» из freeze для критичных фич (практика из SRE Workbook).

## Теория

### Математика бюджета

SLO 99.5%, окно 28 дней, трафик 200 000 `POST /orders` в сутки:

- Valid events за окно: 5 600 000.
- Бюджет: 0.5% × 5.6 млн = **28 000 плохих запросов**.
- Ровный расход: 1 000 плохих в сутки (burn rate 1).
- Инцидент: 20% ошибок в течение 1 часа = ~1 667 плохих. Burn rate в этот час = 20% / 0.5% = **40**. Израсходовано ~6% бюджета.

Burn rate = `error_ratio_за_окно / (1 − SLO)`.

### Почему не алерт «ошибок > 1%»

Пороговый алерт либо шумит (короткие всплески), либо опаздывает. Burn rate связывает алерт с **последствием**: «если так продолжится, бюджет кончится за N часов».

### Multi-window multi-burn-rate (Google SRE Workbook, гл. 5)

| Severity | Burn rate | Длинное окно | Короткое окно | Бюджета потрачено при срабатывании | Действие |
|---|---|---|---|---|---|
| Page | **14.4** | 1 ч | 5 мин | 2% | Будить on-call |
| Page | **6** | 6 ч | 30 мин | 5% | Будить on-call |
| Ticket | **1** | 3 дня | 6 ч | 10% | Задача в рабочее время |

Числа выведены для окна **30 дней**: 14.4 × 1 ч / 720 ч = 2% бюджета. Короткое окно (1/12 длинного) нужно, чтобы алерт **быстро гас** после починки.

```mermaid
flowchart LR
    E[error ratio] --> L{1h > 14.4×budget?}
    E --> S{5m > 14.4×budget?}
    L -- да --> AND((AND))
    S -- да --> AND
    AND --> PAGE[🔔 Page]
    E --> L6{6h > 6×budget?} --> AND2((AND))
    E --> S6{30m > 6×budget?} --> AND2 --> PAGE
    E --> L1{3d > 1×budget?} --> AND3((AND))
    E --> S1{6h > 1×budget?} --> AND3 --> TICKET[🎫 Ticket]
```

### Низкий трафик

При 50 запросах в час одна ошибка = 2% → burn rate 4 при SLO 99.5%. Решения: синтетический трафик, агрегирование нескольких сервисов в один SLO, увеличение минимального числа событий в условии (`and sum(rate(...)) > X`), window-based SLI.

### Error budget policy

Policy — **не** инструмент наказания. Это заранее согласованные правила, чтобы в момент кризиса не спорить. Типичная структура:

| Состояние бюджета | Действия |
|---|---|
| > 50% осталось | Обычный режим, эксперименты, canary с агрессивными шагами |
| 25–50% | Анализ причин расхода на weekly; приоритет на найденные action items |
| < 25% | Только низкорисковые релизы; canary медленнее; обязательный review изменений конфигурации |
| Исчерпан | **Feature freeze**: в прод только фиксы надёжности и security; ≥ 1 инженер команды на надёжность до восстановления |
| Один инцидент съел > 20% | Обязательный postmortem (урок 11) с P1 action items |

Исключения: security-фиксы, юридические требования, «silver bullet» (лимит, например, 2 в квартал, с подписью директора продукта).

Кто подписывает: tech lead/архитектор сервиса, product owner, руководитель инженерии. Когда бюджет **постоянно не тратится** — это тоже сигнал: SLO можно ужесточить или ускорить релизы.

## Практика

Recording rules + алерты в Prometheus (руками; Sloth из урока 8 генерирует то же самое):

```yaml
groups:
  - name: orders-slo-recording
    rules:
      - record: slo:orders_create:error_ratio:rate5m
        expr: |
          sum(rate(http_server_request_duration_seconds_count{http_route="/orders",http_request_method="POST",http_response_status_code=~"5.."}[5m]))
          /
          sum(rate(http_server_request_duration_seconds_count{http_route="/orders",http_request_method="POST"}[5m]))
      # то же для 30m, 1h, 6h, 3d — копии с другим окном
  - name: orders-slo-alerts
    rules:
      - alert: OrdersCreateBudgetBurnFast
        expr: |
          slo:orders_create:error_ratio:rate1h > (14.4 * 0.005)
          and slo:orders_create:error_ratio:rate5m > (14.4 * 0.005)
        labels: { severity: page, service: orders-api }
        annotations:
          summary: "Orders: бюджет горит ×14.4 (2% за час)"
          runbook_url: https://github.com/myorg/orderflow/blob/main/runbooks/orders-availability.md
      - alert: OrdersCreateBudgetBurnSlow
        expr: |
          slo:orders_create:error_ratio:rate6h > (6 * 0.005)
          and slo:orders_create:error_ratio:rate30m > (6 * 0.005)
        labels: { severity: page, service: orders-api }
      - alert: OrdersCreateBudgetBurnTicket
        expr: |
          slo:orders_create:error_ratio:rate3d > (1 * 0.005)
          and slo:orders_create:error_ratio:rate6h > (1 * 0.005)
        labels: { severity: ticket, service: orders-api }
```

Оставшийся бюджет для дашборда:

```promql
1 - (
  (1 - (sum(increase(http_server_request_duration_seconds_count{http_route="/orders",http_request_method="POST",http_response_status_code!~"5.."}[28d]))
        / sum(increase(http_server_request_duration_seconds_count{http_route="/orders",http_request_method="POST"}[28d]))))
  / 0.005
)
```

Error budget в pipeline (gate перед prod-деплоем, урок 4–5):

```csharp
// tools/BudgetGate — консольная утилита, вызывается из CI перед promotion в prod
var prom = new HttpClient { BaseAddress = new Uri(Environment.GetEnvironmentVariable("PROM_URL")!) };
var q = Uri.EscapeDataString("slo:orders_create:budget_remaining:28d");   // recording rule
var json = await prom.GetFromJsonAsync<JsonElement>($"/api/v1/query?query={q}");
var remaining = double.Parse(json.GetProperty("data").GetProperty("result")[0]
    .GetProperty("value")[1].GetString()!, CultureInfo.InvariantCulture);

Console.WriteLine($"Error budget remaining: {remaining:P1}");
var isReliabilityFix = Environment.GetEnvironmentVariable("CHANGE_TYPE") == "reliability";
if (remaining <= 0 && !isReliabilityFix)
{
    Console.Error.WriteLine("Budget exhausted → feature freeze per policy. Set CHANGE_TYPE=reliability for fixes.");
    return 1;
}
return 0;
```

## Грабли

> [!warning] Policy без подписи продукта
> Если product owner не согласовал freeze заранее, при исчерпании бюджета победит дедлайн. Policy подписывают **до** первого инцидента.

> [!warning] Алерты только на быстрый burn
> 14.4× ловит аварии, но не медленную деградацию (1.5× неделю подряд). Ticket-алерт на 1× обязателен.

> [!warning] Бюджет как KPI для наказаний
> «Команда X сожгла бюджет — минус премия» → люди перестают репортить инциденты и подкручивают SLI. Бюджет — инструмент решений, не оценки людей.

> [!warning] Плановые работы съедают бюджет
> Maintenance window без исключения из SLI → «плановый» freeze. Либо планируй работы внутри бюджета (это нормально!), либо явно исключай и сообщай пользователям.

## 💡 Архитектор-угол

Error budget — главный аргумент архитектора в споре о техдолге. Вместо «надо бы переписать синхронную цепочку» — «за квартал 60% бюджета Orders съели таймауты Payments; без асинхронного outbox мы будем в freeze каждый месяц». Бюджет также задаёт **скорость progressive delivery**: при полном бюджете canary 10% → 50% → 100% за 30 минут, при 25% — 1% → 5% → 25% → 100% за день. Это и есть связь SRE и CD, которая делает курс единым.

## Самопроверка

> [!question]- SLO 99.9% за 30 дней. Ошибки 5% в течение 2 часов. Сколько бюджета ушло?
> Burn rate = 5% / 0.1% = 50. Доля бюджета = 50 × 2 ч / 720 ч ≈ 13.9%.

> [!question]- Зачем короткое окно в multi-window алерте?
> Чтобы алерт срабатывал только пока проблема продолжается и быстро гас после починки; длинное окно даёт значимость, короткое — актуальность.

> [!question]- Откуда число 14.4?
> Это burn rate, при котором за 1 час уходит 2% 30-дневного бюджета: 0.02 × 720 / 1 = 14.4.

> [!question]- Бюджет постоянно остаётся почти полным. Что делать?
> Либо SLO слишком мягкий (можно ужесточить), либо команда слишком осторожна — можно релизить чаще/смелее; плюс проверить, что SLI вообще ловит ошибки.

> [!question]- Что обязательно должно быть в error budget policy?
> Действия по порогам расхода, условия freeze и выхода из него, исключения (security, silver bullets), триггеры postmortem, кто подписал и как эскалировать спор.

## Задание

- [ ] Добавить recording rules (5m/30m/1h/6h/3d) и три алерта burn rate для `POST /orders`; `runbook_url` — на файл из урока 10.
- [ ] Выведи на дашборд `orders-slo` оставшийся бюджет и burn rate 1h/6h.
- [ ] Написать `docs/error-budget-policy.md` для OrderFlow по шаблону из теории (с подписантами — хоть и вымышленными).
- [ ] Добавить в promotion workflow (урок 5) шаг `BudgetGate` перед prod; проверить, что при `remaining <= 0` feature-деплой блокируется, а `CHANGE_TYPE=reliability` проходит.
- [ ] Через chaos-эксперимент (`?fail=0.1` из [[12 — Chaos Engineering]]) вызвать fast-burn алерт и замерить время до срабатывания и до затухания.
