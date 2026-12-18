[[11 — Postmortem и learning from incidents|← Урок 11]] · [[00 — Оглавление|Оглавление]] · Следующий: [[13 — Практикум и итоговый тест]]

# Урок 12 — FinOps basics

> [!summary] Коротко
> В облаке каждый инженер принимает финансовые решения: выбрал SKU, забыл удалить окружение, поставил `Premium` «на всякий случай». **FinOps** — практика, где инженерия, финансы и бизнес вместе отвечают за облачные расходы: сначала **видеть** (теги, аллокация, showback), потом **оптимизировать** (rightsizing, резервирования, выключение простаивающего), потом **встроить в процесс** (бюджеты, стоимость в PR, unit economics). Для архитектора главное — мыслить **unit economics**: не «сколько стоит Azure», а «сколько стоит один заказ / один сайт клиента» и как это меняется с ростом.

## Цель

Понимать фазы FinOps Framework, построить стратегию тегирования и аллокации, посчитать unit cost для OrderFlow, настроить бюджеты и анализ в AWS/Azure и показывать изменение стоимости прямо в pull request.

## Термины

- **FinOps Framework** — модель FinOps Foundation: принципы, фазы **Inform → Optimize → Operate**, домены и capabilities.
- **Cost allocation** — привязка расходов к командам/продуктам/клиентам (теги, отдельные аккаунты/подписки).
- **Showback** — показываем команде её расходы без списания денег; **chargeback** — реально списываем с бюджета подразделения/клиента.
- **Unit economics** — стоимость на бизнес-единицу: заказ, активного пользователя, сайт клиента.
- **Rightsizing** — подбор размера ресурса под реальную нагрузку.
- **Commitment discounts** — Reserved Instances / Savings Plans (AWS), Reservations / Savings Plan for compute (Azure).
- **Shared costs** — общие расходы (кластер, сеть, observability), которые надо распределять по правилам.
- **FOCUS** — открытая спецификация формата billing-данных от FinOps Foundation ⚠️ (поддержка у провайдеров — проверь).

## Теория

### Фазы

```mermaid
flowchart LR
    I[Inform<br/>видимость, аллокация,<br/>showback, бюджеты] --> O[Optimize<br/>rightsizing, commitments,<br/>архитектурные изменения]
    O --> OP[Operate<br/>процессы, policy,<br/>стоимость в SDLC]
    OP --> I
```

Это цикл, а не лестница. Большинство команд застревают в Inform: без аллокации оптимизация превращается в «давайте всё уменьшим».

### Аллокация: аккаунты > теги

1. **Структура**: отдельные AWS-аккаунты / Azure-подписки (или resource groups) на окружение и продукт/клиента. Это 100% надёжная аллокация.
2. **Теги** — второй уровень. Минимальный обязательный набор:

| Тег | Пример | Зачем |
|---|---|---|
| `owner` | `team-orders` | Кому звонить / кому показывать |
| `product` / `client` | `orderflow` / `client-acme` | Showback/chargeback клиенту агентства |
| `env` | `dev` / `staging` / `prod` | Сколько стоят непрод-окружения |
| `cost-center` | `cc-1042` | Связь с финансами |
| `ttl` | `2026-12-31` | Автоудаление временных окружений |

Теги enforce'ятся **политикой**: Azure Policy (`deny` / `modify` для обязательных тегов, наследование от resource group), AWS Organizations Tag Policies + SCP. В IaC — `default_tags` в Terraform AWS provider, общий модуль тегов для Bicep.

3. **Shared costs** — правило распределения (пропорционально requests CPU в кластере, поровну, по трафику). Для Kubernetes — OpenCost/Kubecost ⚠️.

### Unit economics

```
cost per order = (стоимость Orders + доля shared: кластер, БД, observability, CDN) / число заказов
```

Пример OrderFlow за месяц: кластер $620 (доля Orders 40% = $248), Azure SQL $380 (доля 60% = $228), observability $150 (доля 30% = $45), Service Bus $10 → $531 / 180 000 заказов = **$0.0030 за заказ**. Метрика, которая растёт быстрее трафика, — сигнал проблемы масштабирования; падающая — эффект экономии масштаба.

Для агентства: **стоимость хостинга на сайт клиента в месяц** vs сумма, которую клиент платит за hosting/support. Удивительно часто это отрицательная маржа.

### Где обычно деньги

| Категория | Типичная утечка | Действие |
|---|---|---|
| Compute | App Service P2v3 на сайт с 50 rps; dev-окружения 24/7 | Rightsizing, auto-shutdown, scale-in ночью |
| Данные | Azure SQL vCore с запасом ×4; снапшоты/бэкапы без retention | Serverless/elastic pool, retention policy |
| Observability | Логи уровня Debug в прод в Log Analytics | Sampling, уровни, Basic/Auxiliary logs ⚠️, retention |
| Сеть | Egress между регионами/AZ, NAT Gateway | Ко-локация, private endpoints, CDN |
| AI | Самая дорогая модель для простых задач | Routing, кэширование промптов, batch |
| Забытое | Неприкреплённые диски, старые IP, пустые планы | Еженедельный отчёт + `ttl` |

### Инструменты

- **AWS**: Cost Explorer (группировка по тегам после активации cost allocation tags), AWS Budgets (+ actions), Cost Anomaly Detection, CUR 2.0 / Data Exports в S3 → Athena, Compute Optimizer.
- **Azure**: Cost Management + Billing (cost analysis по тегам/RG), **Budgets** с action groups, Cost anomaly alerts, Advisor cost recommendations, exports в Storage.
- **В PR**: **Infracost** — считает разницу стоимости по `terraform plan` и комментирует PR ⚠️ (поддержка Bicep/ARM ограничена — проверь).

## Практика

Бюджет в Azure через Bicep (scope — resource group проекта):

```bicep
resource budget 'Microsoft.Consumption/budgets@2023-11-01' = {   // ⚠️ api-version проверь
  name: 'orderflow-prod-monthly'
  properties: {
    category: 'Cost'
    amount: 800
    timeGrain: 'Monthly'
    timePeriod: { startDate: '2027-01-01' }
    filter: { tags: { name: 'product', operator: 'In', values: [ 'orderflow' ] } }
    notifications: {
      actual80: { enabled: true, operator: 'GreaterThan', threshold: 80, contactEmails: [ 'team-orders@example.com' ] }
      forecast100: { enabled: true, operator: 'GreaterThan', threshold: 100, thresholdType: 'Forecasted', contactGroups: [ actionGroupId ] }
    }
  }
}
```

Unit cost: стоимость из Cost Management Query API + число заказов из метрик, раз в сутки:

```csharp
// Worker: считает cost per order за вчера и публикует как метрику для дашборда
public sealed class UnitCostJob(ArmClient arm, IOrderStats stats, IMeterFactory meters, ILogger<UnitCostJob> log)
{
    private readonly Gauge<double> _costPerOrder =
        meters.Create("OrderFlow.FinOps").CreateGauge<double>("orderflow.cost_per_order", unit: "USD"); // Gauge<T> — .NET 9+ ⚠️

    public async Task RunAsync(string subscriptionId, DateOnly day, CancellationToken ct)
    {
        var scope = new ResourceIdentifier($"/subscriptions/{subscriptionId}");
        // Azure.ResourceManager.CostManagement ⚠️ — имена типов и методов проверь по актуальной версии пакета
        var query = new QueryDefinition(ExportType.ActualCost, TimeframeType.Custom,
            new QueryDataset { Granularity = GranularityType.Daily })
        {
            TimePeriod = new QueryTimePeriod(day.ToDateTime(TimeOnly.MinValue), day.ToDateTime(TimeOnly.MaxValue))
        };
        query.Dataset.Aggregation.Add("totalCost", new QueryAggregation("PreTaxCost", FunctionType.Sum));
        query.Dataset.Filter = new QueryFilter { Tags = new QueryComparisonExpression("product", QueryOperatorType.In, ["orderflow"]) };

        var result = await arm.UsageQueryAsync(scope, query, ct);
        var cost = Convert.ToDouble(result.Value.Rows[0][0].ToString(), CultureInfo.InvariantCulture);
        var orders = await stats.CountOrdersAsync(day, ct);

        var unit = orders == 0 ? 0 : cost / orders;
        _costPerOrder.Record(unit);
        log.LogInformation("Cost per order {Day}: {Unit:F4} USD ({Cost:F2} / {Orders})", day, unit, cost, orders);
    }
}
```

Infracost в GitHub Actions (для Terraform-модулей лаборатории):

```yaml
- uses: infracost/actions/setup@v3            # ⚠️ версию проверь
  with: { api-key: ${{ secrets.INFRACOST_API_KEY }} }
- run: |
    infracost breakdown --path=infra --format=json --out-file=/tmp/base.json   # на base-ветке
    infracost diff --path=infra --compare-to=/tmp/base.json --format=json --out-file=/tmp/diff.json
    infracost comment github --path=/tmp/diff.json --repo=$GITHUB_REPOSITORY \
      --pull-request=${{ github.event.pull_request.number }} --github-token=${{ github.token }} --behavior=update
```

## Грабли

> [!warning] Теги «потом»
> Без тегов с первого дня исторические расходы не разложить. Обязательные теги — через policy в `deny`-режиме для новых ресурсов.

> [!warning] Оптимизация без данных
> Покупка 3-летних резервирований до rightsizing = закрепили переплату на 3 года. Сначала rightsizing и стабилизация, потом commitments, начиная с 1 года и ~60–70% базовой нагрузки.

> [!warning] Непрод дороже прода
> 5 feature-окружений × полный стек 24/7. Auto-shutdown, `ttl`, общие dev-ресурсы, эфемерные окружения на PR с автоудалением.

> [!warning] Observability съедает бюджет
> Log Analytics с Debug-логами может стоить больше, чем compute. Sampling трейсов, уровни логов, retention — часть дизайна, а не «потом».

> [!warning] FinOps как задача финансов
> Финансы видят счёт, но не знают, что такое `P2v3`. Без инженеров в контуре оптимизация сводится к «урежьте 20%».

## 💡 Архитектор-угол

Стоимость — **quality attribute** наравне с надёжностью и производительностью; она должна появляться в ADR как явный критерий и в **cost model** архитектуры (сколько стоит система на 10×/100× трафика). Unit cost — мост между инженерией и бизнесом: «переход на асинхронную обработку снизит cost per order с $0.0030 до $0.0018 при росте до 1 млн заказов» — аргумент, понятный CFO. Связь с SRE: каждая «девятка» SLO (урок 8) стоит денег (резервные инстансы, второй регион); error budget и FinOps вместе отвечают на вопрос «сколько надёжности мы можем себе позволить».

## Самопроверка

> [!question]- Назови три фазы FinOps Framework и что происходит в каждой.
> Inform — видимость, аллокация, showback, бюджеты; Optimize — rightsizing, commitments, архитектурные изменения; Operate — процессы, policy, стоимость в SDLC, постоянный цикл.

> [!question]- Showback vs chargeback?
> Showback показывает расходы владельцу без списания; chargeback реально перекладывает стоимость на бюджет подразделения/клиента. Showback — первый шаг, chargeback требует точной аллокации.

> [!question]- Почему отдельные аккаунты/подписки надёжнее тегов?
> Аллокация по границе аккаунта/подписки — 100% и без дисциплины; теги могут отсутствовать, быть с опечатками и не применяются к части расходов (например, к некоторым shared-сервисам).

> [!question]- Что такое unit economics и зачем архитектору?
> Стоимость на бизнес-единицу (заказ, сайт). Показывает, масштабируется ли архитектура экономически, и даёт бизнес-аргумент для архитектурных решений.

> [!question]- Почему commitments покупают после rightsizing?
> Иначе закрепляешь переплату за избыточные ресурсы на 1–3 года.

## Задание

- [ ] Определить обязательные теги OrderFlow и добавить их во все IaC-модули (Terraform `default_tags` / Bicep-модуль тегов); включить Azure Policy или AWS Tag Policy для enforce.
- [ ] Создать бюджет на окружение prod с порогами 80% actual / 100% forecast.
- [ ] Посчитать cost per order за неделю (вручную или через `UnitCostJob`) и вывести на дашборд рядом с SLO.
- [ ] Подключить Infracost (или ручную таблицу стоимости) к PR, меняющим `infra/`.
- [ ] Записать в ADR раздел «Cost model»: стоимость сейчас, при 10× трафике, главные драйверы.
