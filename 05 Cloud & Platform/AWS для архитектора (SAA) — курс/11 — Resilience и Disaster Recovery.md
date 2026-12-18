[[10 — Security services — KMS, Secrets Manager, WAF, GuardDuty|← Урок 10]] · [[00 — Оглавление|Оглавление]] · Следующий: [[12 — Стоимость и FinOps]]

# Урок 11 — Resilience и Disaster Recovery

> [!summary] Коротко
> Устойчивость на AWS строится уровнями: **инстанс** (ASG заменит), **AZ** (multi-AZ: ALB + ASG/ECS в ≥ 2 AZ, RDS Multi-AZ / Aurora, NAT в каждой AZ), **регион** (DR-стратегии). Четыре классические DR-стратегии — **Backup & Restore**, **Pilot Light**, **Warm Standby**, **Multi-site active/active** — различаются RTO/RPO и ценой на порядок каждая. Архитектор выбирает стратегию **от бизнес-требований RTO/RPO**, а не от «хотим как Netflix», и регулярно **проверяет** её учениями (FIS, game days). Паттерны в коде (retry, breaker, idempotency) — в [[Distributed Systems Resilience — курс/00 — Оглавление|курсе Resilience]]; здесь — инфраструктура.

**SAA-домен:** 2 — Resilient (26 %). **⏱️ 3.5 ч**

## Цель

- Переводить требования бизнеса в RTO/RPO и выбирать DR-стратегию с оценкой стоимости.
- Знать механизмы межрегиональной репликации для каждого хранилища (S3 CRR, Aurora Global, DynamoDB Global Tables, AWS Backup cross-region copy).
- Понимать static stability, cell-based architecture и зависимость от control plane.
- Провести эксперимент с AWS Fault Injection Service на OrderFlow.

## Термины

- **RTO (Recovery Time Objective)** — максимально допустимое время простоя.
- **RPO (Recovery Point Objective)** — максимально допустимая потеря данных (во времени).
- **Static stability** — система продолжает работать при отказе зависимости **без** необходимости что-то создавать или менять (ёмкость заранее с запасом на потерю AZ).
- **Blast radius** — масштаб поражения при отказе; уменьшается разделением на ячейки (cells), аккаунты, регионы.
- **Cell-based architecture** — несколько независимых копий стека, клиенты распределены по ячейкам.
- **AWS Backup** — централизованные политики бэкапов (RDS, Aurora, DynamoDB, EFS, EBS, S3…), vault lock, cross-account/cross-region copy.
- **AWS Elastic Disaster Recovery (DRS)** — блочная репликация серверов (EC2/on-prem) в регион восстановления, RPO секунды.
- **Route 53 ARC (Application Recovery Controller)** — routing controls и readiness checks для управляемого переключения регионов ⚠️ (часть функций переименована/реорганизована — проверь название в консоли).
- **FIS (Fault Injection Service)** — управляемые chaos-эксперименты: остановка задач, отключение AZ-сети, задержки API.

## Теория

### Уровни отказа и защита

| Отказ | Защита | Кто переключает |
|---|---|---|
| Процесс/инстанс | ASG/ECS service + ELB health checks | автоматически, секунды–минуты |
| AZ | ≥ 2–3 AZ, ёмкость N+1 на AZ, RDS Multi-AZ/Aurora, NAT per AZ, **zonal shift** ALB/NLB | автоматически или zonal autoshift |
| Сервис AWS в регионе | деградация функциональности, очереди как буфер | приложение |
| Регион | DR-стратегия | решение человека + runbook (обычно) |
| Логическая ошибка (удалили данные, ransomware) | бэкапы, PITR, versioning, Object Lock, отдельный аккаунт для бэкапов | runbook |

**Важно:** репликация защищает от отказа инфраструктуры, но **реплицирует и ошибки**. `DELETE FROM orders` мгновенно приедет в Global Database. От логических ошибок спасают только бэкапы и point-in-time recovery.

### Четыре DR-стратегии

```mermaid
flowchart LR
    BR[Backup & Restore<br/>RPO: часы<br/>RTO: часы-сутки<br/>$] --> PL[Pilot Light<br/>RPO: минуты<br/>RTO: десятки минут<br/>$$]
    PL --> WS[Warm Standby<br/>RPO: секунды<br/>RTO: минуты<br/>$$$]
    WS --> AA[Multi-site active/active<br/>RPO: ~0<br/>RTO: ~0<br/>$$$$]
```

| Стратегия | Что работает в DR-регионе постоянно | Переключение |
|---|---|---|
| **Backup & Restore** | только бэкапы (cross-region copy) и IaC | развернуть всё из Terraform, восстановить из бэкапов |
| **Pilot Light** | данные реплицируются (Aurora Global / CRR), вычисления выключены (ASG min 0, ECS desired 0) | promote БД, масштабировать вычисления, переключить DNS |
| **Warm Standby** | уменьшенная полная копия, принимает (тестовый) трафик | promote, масштабировать до полной ёмкости, DNS |
| **Active/Active** | полная ёмкость в 2+ регионах, трафик в обоих (latency/geo routing) | убрать регион из маршрутизации |

Active/active требует решения **конфликтов записи**: DynamoDB Global Tables (last writer wins, теперь и режим strong consistency для multi-region ⚠️ — проверь доступность), Aurora Global Database **write forwarding** (запись всё равно в primary), или шардирование пользователей по регионам («домашний регион»).

### Межрегиональная репликация данных

| Хранилище | Механизм | Типичный RPO |
|---|---|---|
| S3 | CRR (+ Replication Time Control: 99.99 % за 15 мин) | минуты |
| Aurora | Global Database | < 1 с |
| RDS | cross-region read replica / AWS Backup copy | секунды-минуты / часы |
| DynamoDB | Global Tables | ~1 с (eventual) |
| EBS / EC2 | snapshot copy, DRS | часы / секунды |
| Secrets, KMS | Secrets Manager replication, Multi-Region keys | — |
| ECR | cross-region replication | — |

### Static stability и control plane

Проектируй так, чтобы при отказе AZ **не нужно было запускать новые ресурсы**: в 3 AZ держи по 50 % пиковой ёмкости (потеря одной AZ оставляет 100 %). Запуск новых инстансов во время региональных проблем может не сработать — control plane EC2/ECS перегружен всеми одновременно. DR-переключение через Route 53 **data plane** (health checks, ARC routing controls) надёжнее, чем через изменение DNS-записей API control plane.

## Практика

AWS Backup: ежедневный план с копией в другой регион и в отдельный аккаунт (Terraform):

```hcl
resource "aws_backup_plan" "orderflow" {
  name = "orderflow-daily"
  rule {
    rule_name         = "daily-35d"
    target_vault_name = aws_backup_vault.primary.name
    schedule          = "cron(0 2 * * ? *)"
    lifecycle {
      delete_after = 35
    }
    copy_action {
      destination_vault_arn = "arn:aws:backup:eu-west-1:210987654321:backup-vault:orderflow-dr" # другой регион + backup-аккаунт
      lifecycle {
        delete_after = 90
      }
    }
  }
}

resource "aws_backup_selection" "tagged" {
  name         = "by-tag"
  plan_id      = aws_backup_plan.orderflow.id
  iam_role_arn = aws_iam_role.backup.arn
  selection_tag {
    type  = "STRINGEQUALS"
    key   = "backup"
    value = "daily"
  }
}
```

Приложение, готовое к failover Aurora (на стороне .NET):

```csharp
// 1) Подключение по cluster endpoint (DNS переключается на нового writer'а) — не по endpoint инстанса.
// 2) Короткий DNS TTL в пуле: Npgsql переоткрывает соединения после failover;
//    при Aurora Global — после switchover endpoint меняется → используй global writer endpoint ⚠️ (функция 2024+) или конфиг/Route 53 CNAME.
// 3) Ретраи на транзиентные ошибки при failover:
builder.Services.AddDbContextPool<OrdersDb>(o => o.UseNpgsql(cs, npg => npg.EnableRetryOnFailure(6, TimeSpan.FromSeconds(10), null)));

// 4) Health-эндпоинт региона для Route 53 health check — проверяет, что регион способен обслуживать (БД writable?)
app.MapGet("/health/region", async (OrdersDb db, CancellationToken ct) =>
{
    var readOnly = await db.Database.SqlQueryRaw<bool>("SELECT pg_is_in_recovery() AS \"Value\"").SingleAsync(ct);
    return readOnly ? Results.StatusCode(503) : Results.Ok();
});
```

FIS-эксперимент «остановить 50 % задач ECS-сервиса»:

```json
{
  "description": "Kill half of orderapi tasks",
  "targets": {
    "tasks": { "resourceType": "aws:ecs:task", "resourceTags": { "service": "orderapi" }, "selectionMode": "PERCENT(50)" }
  },
  "actions": {
    "stop": { "actionId": "aws:ecs:stop-task", "targets": { "Tasks": "tasks" } }
  },
  "stopConditions": [{ "source": "aws:cloudwatch:alarm", "value": "arn:aws:cloudwatch:eu-central-1:123456789012:alarm:orderapi-5xx" }],
  "roleArn": "arn:aws:iam::123456789012:role/fis-orderflow"
}
```

`stopConditions` — обязательный предохранитель: эксперимент останавливается, если сработал аларм на пользовательский симптом.

## Грабли

> [!warning] DR-план, который никто не проверял
> Бэкап, из которого ни разу не восстанавливались, — не бэкап. Квартальный restore test с замером реального RTO.

> [!warning] Зависимость DR-региона от основного
> Образы только в ECR основного региона, секреты только там, IaC-state в бакете основного региона, CI/CD-роль только там — DR не развернуть. Реплицируй всё, что нужно для подъёма.

> [!warning] Квоты в DR-регионе
> Лимиты сервисов (vCPU, Lambda concurrency, ENI) в DR-регионе по умолчанию низкие. Подними заранее — при аварии Support не успеет.

> [!warning] «Multi-AZ = DR»
> Multi-AZ защищает от отказа AZ, а не региона и не от логической ошибки. На экзамене это разные ответы.

## 💡 Архитектор-угол

Разговор с бизнесом начинается не с технологий, а с **цены простоя**: сколько стоит час недоступности и сколько стоит потеря часа заказов. Затем для каждой стратегии считаешь годовую стоимость DR-инфраструктуры и показываешь таблицу «стратегия / RTO / RPO / $ в месяц». В 9 из 10 проектов агентства правильный ответ — multi-AZ + Backup & Restore (или Pilot Light) с регулярными учениями, а не active/active. Зафиксируй тиры критичности (Tier 0–3) и стратегию для каждого тира — это готовый раздел в платформенных стандартах.

## Самопроверка

> [!question]- RPO 1 час, RTO 24 часа, минимальная стоимость. Стратегия?
> Backup & Restore: регулярные бэкапы с cross-region copy, IaC для разворачивания в DR-регионе.

> [!question]- RPO несколько секунд, RTO 10 минут, умеренный бюджет, реляционная БД. Стратегия и механизмы?
> Warm Standby: Aurora Global Database, уменьшенная копия вычислений в DR-регионе, Route 53 failover; при аварии — promote/switchover и scale up.

> [!question]- Разработчик случайно удалил таблицу в Aurora Global Database. Поможет ли secondary регион?
> Нет, удаление реплицируется. Нужен PITR (point-in-time restore) или бэкап.

> [!question]- Что такое static stability на примере 3 AZ?
> Ёмкость рассчитана так, чтобы потеря одной AZ не требовала запуска новых ресурсов: например, 3 × 50 % пика, после потери AZ остаются 100 %.

> [!question]- Как убедиться, что ECS-сервис переживает потерю половины задач без ошибок для пользователей?
> FIS-эксперимент `aws:ecs:stop-task` с stop condition на аларм 5xx; наблюдать метрики и время восстановления.

## Задание

- [ ] Записать в `docs/dr.md`: тир OrderFlow, целевые RTO/RPO, выбранная стратегия и почему не соседняя, ежемесячная стоимость DR.
- [ ] Настроить AWS Backup для Aurora и DynamoDB (тег `backup=daily`) с копией в другой регион; выполнить restore в новый кластер и замерить время.
- [ ] Включить S3 CRR для бакета счетов в DR-регион.
- [ ] Провести FIS-эксперимент «остановить 50 % задач OrderApi» с stop condition; записать наблюдения.
- [ ] (Расширенно) Pilot Light: Terraform-workspace `dr` в `eu-west-1` с ECS desired 0 и runbook переключения.
