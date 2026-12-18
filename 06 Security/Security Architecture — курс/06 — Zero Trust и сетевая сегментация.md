[[05 — Identity Architecture — OAuth 2.1, OIDC, BFF, DPoP|← Урок 5]] · [[00 — Оглавление|Оглавление]] · Следующий: [[07 — Secrets и ключи]]

# Урок 6 — Zero Trust и сетевая сегментация

> [!summary] Коротко
> Zero trust (NIST SP 800-207) — не продукт, а принцип: **доступ решается по проверенной identity, состоянию устройства/сервиса и политике на каждом запросе, а не по тому, что запрос пришёл «изнутри сети»**. Но сеть не становится бесполезной: сегментация, private endpoints и отказ от публичных адресов у баз данных — это слой defense in depth и способ сжать blast radius. Архитектор комбинирует оба: **identity — основной контроль, сеть — ограничитель ущерба**.

## Цель

Уметь спроектировать сетевую схему для PaaS-приложения на Azure и AWS без публичных эндпоинтов у данных, понимать, когда нужен mTLS, и не скатываться в «zero trust ради галочки».

## Термины

- **Perimeter model** — «внутри сети — свои»; один пробитый сервер = доступ ко всему.
- **PEP / PDP** — Policy Enforcement Point (где применяется решение: gateway, sidecar, middleware) / Policy Decision Point (где принимается).
- **Microsegmentation** — сегменты на уровне отдельных сервисов, а не «DMZ + LAN».
- **Private endpoint / PrivateLink** — частный IP PaaS-сервиса внутри вашей VNet/VPC; публичный доступ можно выключить.
- **VNet integration** (App Service) — исходящий трафик приложения идёт в VNet.
- **Egress control** — контроль исходящих соединений (куда сервису можно ходить).
- **mTLS** — обе стороны TLS предъявляют сертификаты; сервис аутентифицирует сервис.
- **Blast radius** — сколько всего скомпрометировано при взломе одного компонента.

## Теория

### Принципы zero trust по NIST SP 800-207 (сжато)

1. Все данные и сервисы — ресурсы; доступ к каждому — отдельное решение.
2. Связь защищена **независимо от расположения в сети** (TLS и внутри).
3. Доступ выдаётся **на сессию/запрос**, с минимальными правами.
4. Решение динамическое: identity, состояние клиента, поведение, контекст.
5. Мониторинг состояния всех активов и постоянная переоценка.

Для веб-проекта агентства это переводится в: каждый вызов аутентифицирован токеном/managed identity; БД не принимает соединений из интернета; сервис может ходить только туда, куда нужно; всё логируется.

### Целевая схема на Azure (App Service)

```mermaid
flowchart LR
    I((Интернет)) --> FD[Front Door + WAF]
    FD -- private link origin<br/>или access restriction<br/>по service tag + X-Azure-FDID --> WEB[App Service<br/>Umbraco + BFF]
    subgraph VNET[VNet]
      subgraph SN1[snet-app-integration]
        WEB
        API[App Service<br/>Portal API<br/>доступ только из VNet]
        CHAT[Chat service]
      end
      subgraph SN2[snet-private-endpoints]
        PE1[PE Azure SQL]
        PE2[PE Blob]
        PE3[PE Key Vault]
        PE4[PE AI Search]
      end
    end
    WEB --> API
    WEB & API & CHAT --> PE1 & PE2 & PE3
    CHAT --> PE4
    CHAT -- egress через NAT/Firewall<br/>allowlist --> LLM[LLM provider]
```

- **Входящий**: только через Front Door/WAF; прямой `*.azurewebsites.net` закрыт access restrictions (service tag `AzureFrontDoor.Backend` + проверка заголовка `X-Azure-FDID` с ID вашего профиля — иначе любой чужой Front Door пройдёт).
- **Portal API**: без публичного доступа, private endpoint или access restriction «только из VNet».
- **Данные**: Azure SQL, Storage, Key Vault, AI Search — `publicNetworkAccess: Disabled`, private endpoints + Private DNS zones.
- **Исходящий**: VNet integration + NAT Gateway / Azure Firewall с allowlist FQDN (LLM-провайдер, платёжка, SMTP).

### Та же схема на AWS

| Azure | AWS |
|---|---|
| Front Door + WAF | CloudFront + AWS WAF → ALB |
| App Service + VNet integration | ECS Fargate / App Runner в private subnets |
| Private endpoint | VPC interface endpoint (PrivateLink), gateway endpoint для S3/DynamoDB |
| NSG | Security groups (stateful, по ссылке на другие SG) + NACL |
| Azure Firewall / NAT GW | NAT Gateway + AWS Network Firewall / egress proxy |
| Private DNS zone | Route 53 private hosted zone |

Bedrock доступен через VPC interface endpoint — трафик к LLM не выходит в интернет ⚠️ (проверь доступность endpoint для нужного региона).

### Когда нужен mTLS

| Сценарий | Рекомендация |
|---|---|
| Монолит/несколько App Service, токены OAuth между сервисами | Достаточно TLS + токены (managed identity / client credentials) |
| Kubernetes, десятки сервисов | Service mesh (Istio/Linkerd) — mTLS «бесплатно» для приложения + авторизационные политики |
| B2B-интеграция, партнёр присылает webhooks/вызовы | mTLS или подписанные запросы (HMAC), плюс IP allowlist как доп. слой |
| IoT / роботы / edge | Сертификат устройства (mTLS) — основной способ идентификации |

mTLS подтверждает **какой сервис** звонит, но не **от имени какого пользователя** — поэтому в zero trust они дополняют друг друга. Подробно про mTLS в gRPC — [[gRPC и SignalR — курс/11 — Authentication, TLS и mTLS|урок 11 курса gRPC]].

## Практика

ASP.NET Core принимает клиентский сертификат партнёра (Kestrel напрямую; за App Service/ALB сертификат приходит заголовком — нужен `AddCertificateForwarding`):

```csharp
builder.WebHost.ConfigureKestrel(k => k.ConfigureHttpsDefaults(h =>
    h.ClientCertificateMode = ClientCertificateMode.RequireCertificate));

builder.Services.AddAuthentication(CertificateAuthenticationDefaults.AuthenticationScheme)
    .AddCertificate(o =>
    {
        o.AllowedCertificateTypes = CertificateTypes.Chained;
        o.ChainTrustValidationMode = X509ChainTrustMode.CustomRootTrust;
        o.CustomTrustStore = [X509Certificate2.CreateFromPemFile("certs/partner-ca.pem")];
        o.RevocationMode = X509RevocationMode.Online;
        o.Events = new CertificateAuthenticationEvents
        {
            OnCertificateValidated = ctx =>
            {
                var allowed = new[] { "3F2A...", "9BC1..." }; // pinned thumbprints партнёров
                if (!allowed.Contains(ctx.ClientCertificate.Thumbprint)) ctx.Fail("Unknown partner");
                else ctx.Success();
                return Task.CompletedTask;
            }
        };
    });

// За App Service: сертификат приходит в заголовке X-ARR-ClientCert
builder.Services.AddCertificateForwarding(o => o.CertificateHeader = "X-ARR-ClientCert");
```

Сетевые guardrails как код (Bicep-фрагмент, ⚠️ версии API сверить):

```bicep
resource sql 'Microsoft.Sql/servers@2023-08-01-preview' = {
  name: 'sql-portal-prod'
  location: location
  properties: {
    publicNetworkAccess: 'Disabled'
    minimalTlsVersion: '1.2'
    administrators: { azureADOnlyAuthentication: true /* + admin group */ }
  }
}
```

Политика для всей подписки — **Azure Policy** «Deny public network access for SQL/Storage/Key Vault» (на AWS — SCP/Config rules). Так защита не зависит от внимательности того, кто пишет конкретный Bicep.

## Грабли

> [!warning] Access restriction по service tag без проверки X-Azure-FDID
> Service tag `AzureFrontDoor.Backend` общий для всех клиентов Azure. Без проверки ID вашего профиля любой может направить свой Front Door на ваш origin в обход WAF.

> [!warning] Private endpoint есть, публичный доступ не выключен
> Private endpoint сам по себе не закрывает публичный адрес. Нужно явно `publicNetworkAccess: Disabled`.

> [!warning] Забыли Private DNS
> Без Private DNS zone приложение резолвит публичный адрес и либо не подключается, либо идёт через интернет.

> [!warning] «У нас zero trust» = купили продукт
> Если сервисы внутри по-прежнему доверяют друг другу без аутентификации, а сервисный аккаунт имеет `db_owner`, никакой ZTNA-продукт этого не исправит.

> [!warning] Egress никто не контролирует
> Без контроля исходящего трафика SSRF, скомпрометированный пакет или prompt-injected агент свободно выносит данные наружу.

## 💡 Архитектор-угол

Сеть в PaaS дорогая не деньгами, а **сложностью**: private DNS, VNet integration, отладка «почему не коннектится». Для маленьких проектов агентства разумный компромисс: Front Door/WAF спереди, private endpoints только для БД и Key Vault, managed identity везде, egress allowlist для LLM. Полная схема — для клиентов с PII и требованиями регулятора. Запиши уровень в ADR как осознанный выбор, а не как «не успели». Инфраструктуру — только кодом (см. [[Terraform — обучающий гайд]]); в Kubernetes — NetworkPolicy и mesh (см. [[Kubernetes — обучающий гайд]]).

## Самопроверка

> [!question]- Что меняет zero trust по сравнению с perimeter-моделью?
> Доверие решается по identity и политике на каждый запрос, а не по расположению в сети; внутренний трафик тоже аутентифицируется и шифруется.

> [!question]- Зачем сетевая сегментация, если есть zero trust?
> Defense in depth и ограничение blast radius: украденный токен или RCE на одном сервисе не даёт прямого сетевого доступа к БД.

> [!question]- Почему access restriction только по service tag Front Door недостаточно?
> Тег общий для всех клиентов Azure; нужно проверять `X-Azure-FDID` своего профиля (или использовать Private Link origin).

> [!question]- Что подтверждает mTLS и чего он не даёт?
> Подтверждает identity сервиса/устройства; не передаёт identity пользователя и не заменяет авторизацию на уровне ресурса.

> [!question]- Какие три шага нужны, чтобы Azure SQL был доступен только по private endpoint?
> Создать private endpoint, настроить Private DNS zone, выключить public network access.

## Задание

- [ ] Нарисуй сетевую схему Agency Portal для Azure и её AWS-эквивалент в `docs/security/network.md`.
- [ ] Для каждого компонента запиши: входящие источники, исходящие назначения, способ аутентификации.
- [ ] Добавь в Bicep/Terraform лабы `publicNetworkAccess: Disabled` для SQL и Key Vault и private endpoints.
- [ ] Обнови threat model: какие угрозы закрыла сегментация, какие остались за identity.
