[[03 — VPC и сеть|← Урок 3]] · [[00 — Оглавление|Оглавление]] · Следующий: [[05 — Storage — S3, EBS, EFS]]

# Урок 4 — Compute: EC2, ECS, EKS, Lambda

> [!summary] Коротко
> Для ASP.NET Core на AWS есть шкала от «полный контроль» до «ноль инфраструктуры»: **EC2 + ASG** → **ECS на EC2** → **ECS на Fargate** → **App Runner / Elastic Beanstalk** → **Lambda**; сбоку стоит **EKS**, если организация уже живёт в Kubernetes. Для типичного API агентства дефолт — **ECS Fargate за ALB**: контейнер, без управления серверами, предсказуемая цена. Lambda — для событийной и неравномерной нагрузки; EKS — когда платформа и навыки K8s уже есть. Балансировщики: **ALB** (HTTP, L7, path/host routing, WebSocket, gRPC) и **NLB** (L4, статические IP, сверхнизкая задержка, PrivateLink).

**SAA-домены:** 2 (Resilient), 3 (High-Performing), 4 (Cost). **⏱️ 4.5 ч**

## Цель

- Аргументированно выбирать платформу под ASP.NET Core / Umbraco / фоновые воркеры.
- Знать механику ASG (health checks, scaling policies, lifecycle hooks) и ALB (target groups, правила, deregistration delay).
- Развернуть OrderApi на ECS Fargate за ALB.

## Термины

- **Instance family** — `m7g`/`m8g` (general, Graviton ARM), `c` (compute), `r` (memory), `t` (burstable с CPU credits).
- **Graviton** — ARM-процессоры AWS; .NET 8+ работает на `linux-arm64` нативно, обычно ~20 % дешевле за ту же производительность ⚠️ (проверяй бенчмарком своего приложения).
- **Purchase options** — On-Demand, Savings Plans/RI, **Spot** (до −90 %, могут отобрать с 2-минутным предупреждением), Dedicated.
- **ASG** — Auto Scaling Group: desired/min/max, launch template, health checks, scaling policies.
- **Target tracking** — держать метрику на цели (CPU 50 %, `RequestCountPerTarget` 1000).
- **ECS** — оркестратор AWS: **cluster → service → task (task definition)**; capacity providers: Fargate, Fargate Spot, EC2 ASG.
- **EKS** — managed Kubernetes control plane; data plane: managed node groups, Karpenter, Fargate, **EKS Auto Mode**.
- **ALB / NLB / GWLB** — L7 HTTP / L4 TCP-UDP-TLS / прозрачные appliance (файрволы).

## Теория

### Дерево выбора для .NET-нагрузки

```mermaid
flowchart TD
    A[Новая .NET-нагрузка] --> B{Событийная, короткая,<br/>неравномерная? <15 мин}
    B -- да --> L[Lambda<br/>урок 08]
    B -- нет --> C{Уже есть K8s-платформа<br/>и команда?}
    C -- да --> K[EKS]
    C -- нет --> D{Нужен контроль ОС,<br/>Windows/IIS, лицензии,<br/>GPU, спец. железо?}
    D -- да --> E[EC2 + ASG<br/>или ECS на EC2]
    D -- нет --> F{Один простой веб-сервис,<br/>минимум настроек?}
    F -- да --> AR[App Runner ⚠️<br/>или Beanstalk]
    F -- нет --> FG[ECS on Fargate ✅ дефолт]
```

| Критерий | EC2 + ASG | ECS Fargate | EKS | Lambda |
|---|---|---|---|---|
| Ops-нагрузка | высокая (AMI, патчи) | низкая | высокая (апгрейды, аддоны) | минимальная |
| Масштабирование | минуты | ~1 мин на task | под — секунды, нода — минуты | мс–секунды, до тысяч конкурентно |
| Цена при постоянной нагрузке | дешевле всего (+SP/Spot) | +~20–30 % к EC2 ⚠️ | EC2 + $0.10/ч за кластер ⚠️ | дорого при 24/7 |
| Цена при простое | платишь | платишь за min tasks | платишь | 0 |
| Длительность | ∞ | ∞ | ∞ | ≤ 15 мин |
| Windows-контейнеры | да | да (ограничения) | да (node groups) | нет |
| Переносимость | — | контейнер | максимальная | низкая |

**Umbraco** (stateful медиа, кэш, back-office, scheduled publishing) лучше ложится на ECS Fargate/EC2 с медиа в S3 и общим кэшем, чем на Lambda. С несколькими инстансами Umbraco помни про роли: один scheduling publisher, остальные subscribers ⚠️ (load balancing в docs.umbraco.com).

### EC2 Auto Scaling

- **Health checks**: EC2 (инстанс жив) и **ELB** (target group health check). Включай ELB health check в ASG — иначе «живой» инстанс с упавшим Kestrel не заменится.
- **Scaling policies**: target tracking (дефолт), step scaling, scheduled (утренний пик), **predictive** (ML по истории).
- **Lifecycle hooks**: пауза при запуске/остановке — прогреть кэш, дослать логи, выйти из кластера.
- **Instance refresh** — роллинг-замена на новый launch template (AMI). **Warm pools** — заранее подготовленные остановленные инстансы для медленно стартующих приложений.
- **Mixed instances policy** — On-Demand база + Spot сверху, несколько типов инстансов для устойчивости Spot.

### Elastic Load Balancing

- ALB: listener (443) → rules (host/path/header/query) → **target groups** (instance, IP, Lambda). Sticky sessions, аутентификация через Cognito/OIDC на listener, WebSocket, HTTP/2, gRPC.
- **Deregistration delay** (по умолчанию 300 с) — время на завершение запросов при scale-in/деплое. Для API часто достаточно 30 с; согласуй с `HostOptions.ShutdownTimeout` в .NET.
- Cross-zone load balancing — у ALB включён всегда, у NLB по умолчанию выключен.
- ALB не даёт статических IP → если клиенту нужен whitelist IP: NLB (EIP на AZ) перед ALB или Global Accelerator.

### ECS глубже

- **Task definition**: образ, CPU/память (на Fargate — фиксированные комбинации), порты, env, `secrets` (из Secrets Manager/SSM), log driver (`awslogs` или FireLens), `runtimePlatform` (`LINUX/ARM64`), task role и execution role (урок 02).
- **Service**: desired count, размещение по AZ, интеграция с ALB target group, **deployment**: rolling (с `minimumHealthyPercent`/`maximumPercent` и **circuit breaker с rollback**) или blue/green (теперь нативно в ECS ⚠️ ранее только через CodeDeploy).
- **Service Connect** — service discovery + клиентские метрики между сервисами без отдельного mesh.
- Scaling: Application Auto Scaling — target tracking по CPU/памяти/`ALBRequestCountPerTarget`.

### EKS — когда оправдан

Если организация уже стандартизировала Kubernetes (Helm, GitOps, Argo CD), нужна переносимость между облаками или экосистема (KEDA, сервис-меш). Иначе для команды .NET-разработчиков ECS даёт 80 % пользы за 20 % сложности. **EKS Auto Mode** и **Karpenter** заметно снижают ops-нагрузку на ноды. Подробно K8s — [[Kubernetes — обучающий гайд]].

## Практика

Dockerfile для .NET 10 на Graviton (multi-stage, non-root, chiseled):

```dockerfile
FROM mcr.microsoft.com/dotnet/sdk:10.0 AS build
ARG TARGETARCH
WORKDIR /src
COPY . .
RUN dotnet publish src/OrderApi -c Release -a $TARGETARCH -o /app /p:UseAppHost=false

FROM mcr.microsoft.com/dotnet/aspnet:10.0-noble-chiseled
WORKDIR /app
COPY --from=build /app .
ENV ASPNETCORE_HTTP_PORTS=8080
EXPOSE 8080
ENTRYPOINT ["dotnet", "OrderApi.dll"]
```

Graceful shutdown и health checks в OrderApi:

```csharp
var builder = WebApplication.CreateBuilder(args);
builder.Services.Configure<HostOptions>(o => o.ShutdownTimeout = TimeSpan.FromSeconds(25)); // < stopTimeout ECS (30 c по умолчанию)
builder.Services.AddHealthChecks()
    .AddNpgSql(builder.Configuration.GetConnectionString("Orders")!, tags: ["ready"]); // AspNetCore.HealthChecks.NpgSql

var app = builder.Build();
app.MapHealthChecks("/health/live", new() { Predicate = _ => false });          // для ALB: процесс жив
app.MapHealthChecks("/health/ready", new() { Predicate = r => r.Tags.Contains("ready") });
app.Run();
```

> ALB health check лучше направлять на **liveness**, а не на проверку БД: если Aurora моргнула, ALB выкинет *все* таргеты, и ты получишь 503 вместо деградации. Та же логика, что с breaker'ом и readiness в [[Distributed Systems Resilience — курс/00 — Оглавление|курсе Resilience]].

Terraform — фрагмент ECS-сервиса:

```hcl
resource "aws_ecs_task_definition" "orderapi" {
  family                   = "orderapi"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 512
  memory                   = 1024
  execution_role_arn       = aws_iam_role.orderapi_exec.arn
  task_role_arn            = aws_iam_role.orderapi_task.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }
  container_definitions = jsonencode([{
    name         = "orderapi"
    image        = "${aws_ecr_repository.orderapi.repository_url}:${var.image_tag}"
    portMappings = [{ containerPort = 8080 }]
    secrets      = [{ name = "ConnectionStrings__Orders", valueFrom = aws_secretsmanager_secret.orders_db.arn }]
    logConfiguration = {
      logDriver = "awslogs"
      options = { awslogs-group = "/ecs/orderapi", awslogs-region = "eu-central-1", awslogs-stream-prefix = "app" }
    }
  }])
}

resource "aws_ecs_service" "orderapi" {
  name            = "orderapi"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.orderapi.arn
  desired_count   = 2
  launch_type     = "FARGATE"
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  network_configuration {
    subnets         = module.vpc.private_subnets
    security_groups = [aws_security_group.app.id]
  }
  load_balancer {
    target_group_arn = aws_lb_target_group.orderapi.arn
    container_name   = "orderapi"
    container_port   = 8080
  }
}
```

## Грабли

> [!warning] `t`-инстансы в проде
> Burstable `t3`/`t4g` исчерпывают CPU credits под постоянной нагрузкой и деградируют (или в режиме unlimited — дают неожиданный счёт). Для постоянной нагрузки — `m`/`c`.

> [!warning] Spot для stateful/единственного инстанса
> Spot отберут с 2-минутным уведомлением. Подходит для stateless-воркеров, CI, batch, Fargate Spot для части задач — не для единственного Umbraco-инстанса.

> [!warning] Deregistration delay 300 c
> Каждый деплой «висит» 5 минут на старых таргетах. Подбери под реальную длительность запросов.

> [!warning] Состояние в контейнере
> Медиа, сессии, Data Protection keys в файловой системе контейнера исчезают при замене task. Медиа → S3; Data Protection → `PersistKeysToAWSSystemsManager` ⚠️ (пакет `Amazon.AspNetCore.DataProtection.SSM`) или в БД/Redis; сессии → Redis.

## 💡 Архитектор-угол

Выбор compute — это выбор **операционной модели команды**, а не только технологии. Вопросы в ADR: кто будет патчить ОС? кто обновляет кластер раз в квартал? какой профиль нагрузки (24/7, пики, ночью ноль)? какая стоимость простоя? Для агентства, которое мигрирует клиентов с Azure App Service, ECS Fargate — самый близкий по «ощущению» вариант. Предложи стандартный «paved road»: шаблон Terraform-модуля ECS-сервиса с ALB, логами, алармами и autoscaling, — и новые проекты стартуют за день.

## Самопроверка

> [!question]- Контейнерный API, нагрузка 24/7 с пиками днём, команда не хочет управлять серверами. Что выбрать и как экономить?
> ECS на Fargate с target tracking autoscaling; экономия — Compute Savings Plan (покрывает Fargate), ARM64 (Graviton), Fargate Spot для части задач, если они допускают прерывание.

> [!question]- ASG заменяет инстансы, только когда они «мертвы», но не когда приложение отдаёт 500. Что не так?
> ASG использует только EC2 health checks. Нужно включить ELB health checks, чтобы unhealthy в target group приводил к замене.

> [!question]- Клиенту нужен фиксированный IP для whitelisting на их файрволе, а у тебя ALB. Варианты?
> NLB с Elastic IP на AZ перед ALB (ALB как target NLB) или AWS Global Accelerator (два статических anycast IP).

> [!question]- Когда EKS оправдан, а когда избыточен?
> Оправдан при существующей K8s-платформе/навыках, требовании переносимости, нужде в экосистеме K8s. Избыточен для пары сервисов у команды без K8s-опыта — ECS проще и дешевле в эксплуатации.

> [!question]- Чем task role отличается от instance profile с точки зрения изоляции?
> Task role выдаётся каждому task отдельно — разные сервисы на одном хосте имеют разные права. Instance profile общий на все процессы/контейнеры инстанса.

## Задание

- [ ] Собрать образ OrderApi под `linux/arm64`, запушить в ECR.
- [ ] Развернуть ECS-кластер, task definition и service (2 tasks) за ALB с HTTPS (ACM-сертификат) и health check на `/health/live`.
- [ ] Включить deployment circuit breaker и сломать деплой намеренно (неверный порт) — проверить авто-rollback.
- [ ] Добавить target tracking по `ALBRequestCountPerTarget` и нагрузить через `k6` — записать, сколько секунд до появления новой задачи.
- [ ] ADR `docs/adr/0002-compute.md`: почему Fargate, а не App Runner/EKS/Lambda для OrderApi.
