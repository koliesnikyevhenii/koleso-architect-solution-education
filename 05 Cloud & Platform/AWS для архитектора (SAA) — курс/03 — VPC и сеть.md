[[02 — IAM глубоко|← Урок 2]] · [[00 — Оглавление|Оглавление]] · Следующий: [[04 — Compute — EC2, ECS, EKS, Lambda]]

# Урок 3 — VPC и сеть

> [!summary] Коротко
> VPC — твоя частная сеть в регионе; подсети живут в одной AZ. «Публичная» подсеть — та, у которой в route table есть маршрут на **Internet Gateway**; «приватная» ходит наружу через **NAT Gateway** или не ходит вовсе. К сервисам AWS из приватных подсетей ходят через **VPC endpoints** (gateway — бесплатно для S3/DynamoDB, interface — PrivateLink за деньги). Между VPC — peering или **Transit Gateway**. Снаружи — **Route 53** (DNS, routing policies, health checks) и **CloudFront** (CDN + защита origin). Большая часть сетевых вопросов экзамена — это «как сделать приватно и дёшево».

**SAA-домен:** 1 (Secure) и 4 (Cost) — NAT vs endpoints. **⏱️ 4.5 ч**

## Цель

- Спроектировать VPC для OrderFlow: 3 уровня подсетей × 2–3 AZ, правильные маршруты.
- Понимать разницу SG vs NACL, NAT vs endpoints, peering vs TGW vs PrivateLink.
- Выбирать routing policy Route 53 и знать, когда ставить CloudFront перед ALB.

## Термины

- **CIDR** — диапазон адресов VPC (`10.20.0.0/16`); AWS резервирует 5 адресов в каждой подсети.
- **Internet Gateway (IGW)** — шлюз в интернет для VPC; горизонтально масштабируется, бесплатен.
- **NAT Gateway** — исходящий доступ из приватных подсетей; **зональный**, платный (час + GB).
- **Security Group (SG)** — stateful-файрвол на уровне ENI, только allow-правила, может ссылаться на другую SG.
- **NACL** — stateless-фильтр на уровне подсети, allow и deny, нумерованные правила.
- **Gateway endpoint** — запись в route table для S3/DynamoDB; бесплатно.
- **Interface endpoint (PrivateLink)** — ENI с приватным IP в твоей подсети для сервиса (SQS, Secrets Manager, ECR, Bedrock…); час + GB.
- **VPC peering** — прямое соединение двух VPC, **не транзитивно**.
- **Transit Gateway (TGW)** — региональный маршрутизатор-хаб для многих VPC, VPN и Direct Connect.
- **Route 53** — DNS: public/private hosted zones, alias records, routing policies, health checks, Resolver.
- **CloudFront** — CDN: edge-кэш, TLS на краю, OAC для S3, WAF, Functions/Lambda@Edge.

## Теория

### Эталонная VPC для веб-приложения

```mermaid
flowchart TB
    INET((Internet)) --> IGW[IGW]
    subgraph VPC[VPC 10.20.0.0/16]
      subgraph AZa[AZ a]
        PUBa[public 10.20.0.0/24<br/>ALB, NAT GW a]
        APPa[private-app 10.20.10.0/24<br/>ECS tasks]
        DBa[private-data 10.20.20.0/24<br/>Aurora writer]
      end
      subgraph AZb[AZ b]
        PUBb[public 10.20.1.0/24<br/>ALB, NAT GW b]
        APPb[private-app 10.20.11.0/24]
        DBb[private-data 10.20.21.0/24<br/>Aurora reader]
      end
      S3EP[Gateway endpoint S3]
      IEP[Interface endpoints:<br/>ECR, Logs, Secrets, SQS]
    end
    IGW --> PUBa & PUBb
    APPa -- 0.0.0.0/0 --> PUBa
    APPb -- 0.0.0.0/0 --> PUBb
    APPa & APPb -.-> S3EP & IEP
```

- Три уровня подсетей: **public** (только ALB и NAT), **private-app** (вычисления), **private-data** (БД без маршрута в интернет).
- **NAT Gateway на каждую AZ** — иначе падение AZ с NAT отрезает исходящий трафик всех остальных AZ (и вдобавок платишь за cross-AZ трафик).
- Размер CIDR — с запасом: EKS с VPC CNI выдаёт каждому поду IP из подсети, `/24` заканчивается быстро. И не пересекайся с офисными/другими VPC — иначе peering/TGW невозможен.

### Security Group vs NACL

| | Security Group | NACL |
|---|---|---|
| Уровень | ENI (инстанс, task, Lambda в VPC) | Подсеть |
| Состояние | stateful (ответ разрешён автоматически) | stateless (нужны правила для ephemeral ports 1024–65535) |
| Правила | только allow | allow + deny, по порядку номеров |
| Ссылки | на другие SG (`sg-alb → sg-app → sg-db`) | только CIDR |
| Типичное использование | основной инструмент | блок-лист IP, грубые границы |

Цепочка SG по ссылкам — главный паттерн: `sg-db` разрешает 5432 только от `sg-app`, `sg-app` — 8080 только от `sg-alb`. Никаких CIDR внутри VPC.

### NAT vs VPC endpoints — вопрос денег и безопасности

Трафик ECS → ECR (pull образов), → CloudWatch Logs, → S3, → Secrets Manager без endpoints идёт через NAT и тарифицируется за GB. Для S3/DynamoDB — **gateway endpoint бесплатен и это почти всегда правильный ответ на экзамене**. Interface endpoints стоят денег за час × AZ, но для полностью приватных сред (без NAT вообще) они обязательны: ECS Fargate в приватной подсети без NAT нужны `ecr.api`, `ecr.dkr`, `logs`, S3 gateway (слои образов лежат в S3), плюс `secretsmanager`, `sqs`, `sts` — по необходимости.

Endpoint policy позволяет ограничить, *к каким ресурсам* можно ходить через endpoint (например, только бакеты своей организации — защита от эксфильтрации), а bucket policy с условием `aws:SourceVpce` — что бакет доступен *только* через endpoint.

### Связь между VPC и с on-prem

| Вариант | Масштаб | Транзитивность | Когда |
|---|---|---|---|
| VPC peering | 1:1 | нет | 2–5 VPC, простая топология |
| Transit Gateway | хаб на тысячи VPC | да, route tables TGW | multi-account landing zone (урок 14), on-prem |
| PrivateLink (endpoint service) | сервис → потребители | — | опубликовать **один сервис** за NLB для многих VPC/аккаунтов, даже с пересекающимися CIDR |
| Site-to-Site VPN | on-prem | через VGW/TGW | быстро, через интернет, ~1.25 Gbps на туннель |
| Direct Connect | on-prem | через DX GW | выделенный канал, предсказуемая задержка; для HA — 2 соединения или DX + VPN |

### Route 53

- **Alias record** — как CNAME, но работает на apex (`example.com`) и бесплатен для запросов к ресурсам AWS (ALB, CloudFront, S3 website).
- Routing policies: **simple**, **weighted** (canary 90/10), **latency** (ближайший регион), **failover** (active-passive с health check), **geolocation** (по стране — для compliance/локализации), **geoproximity** (с bias), **multivalue answer** (до 8 здоровых IP), **IP-based**.
- Private hosted zone — внутренние имена в VPC; **Route 53 Resolver endpoints** — DNS между VPC и on-prem.

### CloudFront перед приложением

Для Nuxt/Vue-фронтов и медиа Umbraco: статика из S3 через **Origin Access Control** (бакет не публичный), API — второй origin на ALB. Плюсы: TLS и кэш на краю, меньше нагрузки на origin, WAF на CloudFront, Shield Standard бесплатно. Чтобы ALB не обходили напрямую — managed prefix list CloudFront в SG ALB или секретный заголовок, проверяемый правилом ALB/WAF. *Global Accelerator* — альтернатива для не-HTTP (TCP/UDP) и статических anycast-IP, без кэширования.

## Практика

Terraform (через официальный модуль) — VPC для лабы:

```hcl
module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 6.0" # ⚠️ проверь последнюю мажорную версию в registry

  name = "orderflow-lab"
  cidr = "10.20.0.0/16"
  azs  = ["eu-central-1a", "eu-central-1b"]

  public_subnets   = ["10.20.0.0/24", "10.20.1.0/24"]
  private_subnets  = ["10.20.10.0/24", "10.20.11.0/24"]
  database_subnets = ["10.20.20.0/24", "10.20.21.0/24"]

  enable_nat_gateway     = true
  single_nat_gateway     = true   # лаба: экономия; прод: one_nat_gateway_per_az = true
  enable_dns_hostnames   = true
  create_database_subnet_route_table = true
}

resource "aws_vpc_endpoint" "s3" {
  vpc_id            = module.vpc.vpc_id
  service_name      = "com.amazonaws.eu-central-1.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = module.vpc.private_route_table_ids
}
```

SG-цепочка:

```hcl
resource "aws_security_group" "db" {
  vpc_id = module.vpc.vpc_id
  ingress {
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id] # ссылка на SG, не CIDR
  }
}
```

Диагностика: **VPC Reachability Analyzer** (путь между двумя ENI с объяснением, где отсекло) и **VPC Flow Logs** (ACCEPT/REJECT на уровне ENI) — первые инструменты при «не коннектится».

```bash
aws ec2 create-flow-logs --resource-type VPC --resource-ids vpc-0abc \
  --traffic-type REJECT --log-destination-type cloud-watch-logs \
  --log-group-name /vpc/orderflow-lab --deliver-logs-permission-arn arn:aws:iam::123456789012:role/flowlogs --profile lab
```

## Грабли

> [!warning] Один NAT Gateway на все AZ в проде
> Экономия ~$35/мес ⚠️ оборачивается тем, что падение одной AZ рвёт исходящий трафик всем. На экзамене «highly available outbound» = NAT GW в каждой AZ.

> [!warning] Lambda в VPC без NAT/endpoints
> Lambda, подключённая к VPC, теряет доступ в интернет и к публичным API AWS. Нужна приватная подсеть с NAT или interface endpoints. И не подключай Lambda к VPC без нужды (только если ходит в RDS/ElastiCache).

> [!warning] Пересекающиеся CIDR
> Все VPC созданы с `10.0.0.0/16` по умолчанию → peering и TGW невозможны. Заведи IPAM / таблицу диапазонов с первого аккаунта.

> [!warning] Cross-AZ трафик
> Передача данных между AZ платная в обе стороны. Болтливые микросервисы и NAT в чужой AZ дают неожиданную строку в счёте.

## 💡 Архитектор-угол

Сеть — самое дорогое для переделки решение: CIDR и топологию после запуска почти не меняют. Поэтому архитектор фиксирует в ADR: схему адресации на годы вперёд (с IPAM), модель связности (hub-and-spoke на TGW с инспекционной VPC или просто peering), egress-стратегию (централизованный NAT/firewall vs per-VPC) и политику «приватно по умолчанию» (endpoints, нет публичных IP у вычислений). Для Umbraco-проектов агентства самое частое улучшение — CloudFront + OAC для медиа и закрытый ALB.

## Самопроверка

> [!question]- Инстансы в приватной подсети должны скачивать обновления из интернета, но не принимать входящие соединения. Решение с HA?
> NAT Gateway в публичной подсети каждой AZ, маршрут `0.0.0.0/0` из приватных route tables на NAT своей AZ.

> [!question]- Приложение в приватной подсети читает много данных из S3; счёт за NAT огромный. Как уменьшить без изменения кода?
> Gateway VPC endpoint для S3 — бесплатный, трафик идёт мимо NAT. Код не меняется, меняются маршруты.

> [!question]- VPC A пирится с B, B — с C. Может ли A ходить в C?
> Нет, peering не транзитивен. Нужен peering A–C или Transit Gateway.

> [!question]- Нужно заблокировать конкретный вредоносный IP для всей подсети. SG или NACL?
> NACL — у SG нет deny-правил. Для HTTP-уровня лучше WAF IP set на ALB/CloudFront.

> [!question]- SaaS-провайдер хочет дать 200 клиентам приватный доступ к своему API, у клиентов пересекаются CIDR. Решение?
> PrivateLink: endpoint service за NLB у провайдера, interface endpoints у клиентов. Пересечение CIDR не мешает, сети не объединяются.

> [!question]- Active-passive между двумя регионами через DNS — какая routing policy?
> Failover routing с health check на primary; при провале health check Route 53 отдаёт secondary.

## Задание

- [ ] Описать в `infra/network.tf` VPC лабы (2 AZ, 3 уровня подсетей, один NAT для экономии — с комментарием, что в проде иначе), S3 gateway endpoint.
- [ ] Создать SG `alb`, `app`, `db` с цепочкой ссылок.
- [ ] Включить Flow Logs (REJECT) и проверить Reachability Analyzer путь `app → db:5432`.
- [ ] В ADR-черновике `docs/adr/0001-network.md` записать: CIDR, AZ, egress-стратегию, какие interface endpoints нужны для прода без NAT и сколько они стоят в месяц.
