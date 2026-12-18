# Kubernetes — обучающий гайд

> [!summary] Коротко
> Kubernetes — оркестратор контейнеризированных приложений. Ты описываешь желаемое состояние, а control plane старается привести кластер к нему. Это система управления развертыванием и работой приложений, а не просто «Docker на нескольких серверах».

## Ментальная модель

- **Cluster** состоит из control plane и worker nodes.
- Ты отправляешь объект через API.
- **Controllers** сравнивают желаемое и текущее состояние и выполняют reconciliation.
- **Pod** — минимальная единица запуска, обычно с одним основным контейнером.
- Контейнер эфемерен: Pod может исчезнуть и быть создан заново. Важные данные требуют persistent storage.

## Главные объекты

| Объект | Для чего |
|---|---|
| Pod | Запуск контейнера(ов), временная единица |
| Deployment | Реплики stateless-приложения, rollout и rollback |
| Service | Стабильный сетевой адрес для набора Pod по labels/selectors |
| ConfigMap | Нечувствительная конфигурация |
| Secret | Конфигурационные данные, которые нужно защищать; сам объект не гарантирует безопасное хранение без настройки кластера |
| Namespace | Логическая область разделения ресурсов |
| Job / CronJob | Разовая или периодическая задача |
| StatefulSet | Стабильные идентификаторы/хранилище для stateful workloads |
| PersistentVolumeClaim | Запрос приложения на постоянное хранилище |
| Ingress / Gateway API | Входящий HTTP(S) трафик; нужен соответствующий controller/implementation |

## Перед Kubernetes: контейнеры

Для .NET API собери Docker image: publish приложения в build stage, runtime image — в финальном stage, конфигурация через environment variables, процесс работает не от root при возможности. Проверь `docker run`, порт, health endpoint, корректный shutdown и отсутствие секретов в image.

## Лабораторный трек

### 1. Локальный кластер

Используй kind, minikube или другой локальный Kubernetes-дистрибутив. Установи `kubectl`. Отдельно пойми, что локальный кластер упрощает сеть и доступность, поэтому его поведение не полностью совпадает с облачным.

### 2. Первый deployment

Опиши Deployment для .NET API, затем Service типа ClusterIP. Примени манифест через `kubectl apply`. Посмотри `get pods`, `describe`, `logs`, `events`, `get endpoints`. Удали Pod и наблюдай, как Deployment создаёт замену.

### 3. ConfigMap и Secret

Вынеси настройки среды в ConfigMap, строку подключения — в Secret (учебное значение). Не записывай production-секреты в git или открытый YAML. Пойми, когда изменение env требует перезапуска Pod.

### 4. Пробы и ресурсы

- `startupProbe` даёт медленно стартующему приложению время подняться.
- `readinessProbe` решает, готов ли Pod получать трафик.
- `livenessProbe` выявляет застрявший процесс; неверная проба может устроить restart loop.
- `requests` влияют на планирование; `limits` ограничивают потребление и могут привести к throttling/OOM.

Добавь probes и разумные requests/limits. Сымитируй неверный путь health endpoint и посмотри последствия.

### 5. Rollout и диагностика

Обнови image tag, наблюдай `kubectl rollout status`, сравни ReplicaSet, сделай rollback. Сломай image name, изучи `ImagePullBackOff`; сломай конфигурацию, изучи логи приложения; проверь `CrashLoopBackOff`.

### 6. Связность и состояние

Объясни DNS имя Service внутри namespace, labels/selectors и почему Pod IP нельзя хардкодить. Для stateful сервиса изучи StatefulSet + PVC, но не делай вывод, что каждый сервис нужно запускать в Kubernetes. Управляемая база данных часто проще и надёжнее собственного stateful-кластера.

### 7. Мини-проект

Разверни API и (по желанию) Redis/Elasticsearch в dev-кластере. Для данных предпочтительно использовать внешний managed service или временное локальное хранилище; обозначь, что потеряется при удалении кластера. Добавь README-команды для поднятия, проверки, логов и очистки.

## Типовой цикл диагностики

1. `kubectl get pods -A` — состояние и namespace.
2. `kubectl describe pod ...` — события, scheduling, probes, image pull.
3. `kubectl logs ...` и при перезапуске `kubectl logs --previous ...`.
4. Проверить Service selector и endpoints.
5. Проверить env/config, ресурсы, DNS и сетевые политики.
6. Сверить фактическое состояние с YAML и rollout history.

## Частые ошибки

> [!warning] Kubernetes добавляет сложность и собственную операционную нагрузку
> Не мигрируй приложение в Kubernetes только ради современного стека. Сначала нужны требования к масштабированию, доступности, релизам и эксплуатации.

- Не использовать `latest` как production image tag.
- Не считать ConfigMap/Secret системой управления секретами без защиты etcd/RBAC/encryption и внешней интеграции.
- Не путать Pod с долговечным сервером.
- Не ставить слишком жёсткие limits без наблюдения за нагрузкой.
- Не открывать сервис наружу автоматически; Service ClusterIP, NodePort, LoadBalancer и ingress/gateway имеют разные роли.
- Не запускать базу в кластере без плана backup/restore, storage и upgrades.

## Продвинутый трек: от «работает в kind» к продакшену

> [!info] Дополнение 2026-12-18
> Разделы ниже добавлены для цели «Solution Architect»: упаковка манифестов, автомасштабирование, GitOps, выбор managed-кластера и сетевые политики. Факты проверены 2026-12-18 (kubernetes.io, Gateway API, AKS/EKS docs); где не проверено — ⚠️.

### 8. Helm и Kustomize — упаковка манифестов

| | Helm | Kustomize |
|---|---|---|
| Модель | Шаблоны Go templates + `values.yaml` → рендер | Чистый YAML: `base` + `overlays` с патчами |
| Версионирование | Chart с версией, репозиторий/OCI-registry | Нет пакетов, только каталоги в git |
| Сильная сторона | Дистрибуция стороннего ПО (Keycloak, Redis, KEDA), параметризация | Свои сервисы: dev/stage/prod отличаются парой полей |
| Слабая сторона | Шаблоны быстро становятся нечитаемыми, логика в YAML | Нет параметров и зависимостей |
| Встроено | Отдельный CLI | `kubectl apply -k` |

Практический паттерн: **сторонние компоненты — Helm-чарты с зафиксированной версией, свои сервисы — Kustomize** (или один внутренний «golden» Helm-чарт для всех .NET-сервисов компании — это уже platform engineering).

```
deploy/
  base/                 deployment.yaml, service.yaml, kustomization.yaml
  overlays/
    dev/                kustomization.yaml  (replicas: 1, image tag :sha-abc)
    prod/               kustomization.yaml  (replicas: 3, resources, HPA, PDB)
```

```yaml
# overlays/prod/kustomization.yaml
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources: [../../base, hpa.yaml, pdb.yaml]
images:
  - name: orders-api
    newName: myregistry.azurecr.io/orders-api
    newTag: "1.8.3"
patches:
  - target: { kind: Deployment, name: orders-api }
    patch: |-
      - op: replace
        path: /spec/replicas
        value: 3
```

Упражнение: вынести манифесты мини-проекта в `base` + `overlays/dev|prod`, поставить Redis через Helm с `--version`, сравнить `kubectl kustomize overlays/prod` и `helm template`.

> [!warning] Секреты в values
> `values.yaml` и overlays лежат в git. Секреты — через External Secrets Operator / Secrets Store CSI Driver (Key Vault, AWS Secrets Manager) или Sealed Secrets/SOPS, не через `--set password=…` в CI-логах.

### 9. HPA и KEDA — автомасштабирование

- **HPA** (HorizontalPodAutoscaler, `autoscaling/v2`) масштабирует реплики по CPU/памяти или custom/external metrics. Требует `requests` — проценты считаются от них.
- **KEDA** (CNCF graduated) — event-driven autoscaling: смотрит на внешние источники (длина очереди RabbitMQ/SQS/Service Bus, lag Kafka, Prometheus-запрос, cron) и сам создаёт HPA; умеет масштабировать **до нуля**.
- **Cluster autoscaling** — добавляет ноды, когда pod'ам не хватает места: Cluster Autoscaler, **Karpenter** (EKS; на AKS — Node Auto Provisioning на базе Karpenter).
- **VPA** — подбирает requests; с HPA по CPU на одном Deployment не совмещать.

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata: { name: orders-api }
spec:
  scaleTargetRef: { apiVersion: apps/v1, kind: Deployment, name: orders-api }
  minReplicas: 3
  maxReplicas: 12
  metrics:
    - type: Resource
      resource: { name: cpu, target: { type: Utilization, averageUtilization: 65 } }
  behavior:
    scaleDown: { stabilizationWindowSeconds: 300 }   # не дёргаться вниз после пика
---
apiVersion: keda.sh/v1alpha1
kind: ScaledObject
metadata: { name: orders-worker }
spec:
  scaleTargetRef: { name: orders-worker }
  minReplicaCount: 0
  maxReplicaCount: 20
  triggers:
    - type: rabbitmq
      metadata: { queueName: orders, mode: QueueLength, value: "50" }
      authenticationRef: { name: rabbitmq-auth }
```

> [!warning] Масштабирование ≠ производительность
> Для .NET-сервиса проверь: hot path не упирается в БД/внешний API (тогда больше реплик = больше нагрузки на узкое место), connection pool БД рассчитан на `maxReplicas × pool size`, есть PodDisruptionBudget и graceful shutdown (`terminationGracePeriodSeconds` > время дренажа запросов).

### 10. GitOps: Argo CD и Flux

GitOps — желаемое состояние кластера лежит в git, а **агент внутри кластера** тянет его и непрерывно reconcile'ит (pull-модель), вместо `kubectl apply` из CI (push-модель). CI собирает image и коммитит новый tag в config-репозиторий; Argo CD / Flux применяют.

| | Argo CD | Flux |
|---|---|---|
| UI | Богатый веб-UI, визуализация дерева ресурсов | Минимальный, CLI-first |
| Модель | `Application` / `ApplicationSet` | `GitRepository` + `Kustomization` / `HelmRelease` |
| Multi-cluster | Hub-and-spoke из одного Argo CD | Агент в каждом кластере |
| Хорош для | Командам, которым важна видимость и self-service | Platform-командам, «всё как код» |

Подробно (структура репозиториев, promotion между окружениями, где GitOps не нужен) — в [[CI-CD, Platform Engineering и SRE — курс/00 — Оглавление|CI/CD-курс]], урок 5. Здесь достаточно упражнения: поставить Argo CD в kind, указать на `overlays/dev`, изменить replicas в git и увидеть sync; затем вручную `kubectl scale` и увидеть, как Argo CD откатывает drift (self-heal).

> [!tip] Для агентства на App Service
> GitOps имеет смысл, когда есть Kubernetes и несколько окружений/кластеров. Для Umbraco на Azure App Service его аналог — деплой-слоты + IaC + pipeline; не тащи Kubernetes ради GitOps.

### 11. Managed Kubernetes: EKS vs AKS

| Аспект | Amazon EKS | Azure AKS |
|---|---|---|
| Control plane | Платный (почасово за кластер) | Free tier без SLA; Standard tier с SLA — платный |
| «Автопилот» | **EKS Auto Mode** — AWS управляет нодами (Karpenter), add-on'ами, балансировщиками | **AKS Automatic** — преднастроенный кластер: Node Auto Provisioning, workload identity, safeguards включены |
| Сеть pod'ов | VPC CNI: pod получает IP из подсети VPC (следи за ёмкостью подсетей; prefix delegation) | Azure CNI Overlay (pod CIDR отдельно от VNet), опционально Cilium dataplane; kubenet устаревает ⚠️ |
| Вход | AWS Load Balancer Controller (ALB/NLB), Gateway API controller | Application Gateway for Containers, managed NGINX (app routing add-on) ⚠️ сверь статус после ретайра ingress-nginx, Istio add-on |
| Identity pod → облако | **EKS Pod Identity** (проще) или IRSA (OIDC) | **Workload Identity** (federated credential на managed identity) |
| Identity человек → кластер | IAM + EKS access entries | Entra ID + Azure RBAC for Kubernetes |
| Upgrades | Версия control plane вручную/по расписанию; managed node groups / Auto Mode обновляют ноды; extended support платный | Auto-upgrade channels (patch/stable/rapid/node-image), maintenance windows; LTS-версии в Premium tier |
| Наблюдаемость | CloudWatch Container Insights, Managed Prometheus/Grafana | Azure Monitor, Managed Prometheus/Grafana |

Вывод для архитектора: на **AWS-first** проектах (работодатель, израильский рынок) — EKS (с Auto Mode для небольших команд); на **Azure** — AKS Automatic как старт. Главные различия не в Kubernetes, а в **сети** (планирование IP-адресов в VPC CNI) и **identity** (Pod Identity vs Workload Identity) — их и стоит разобрать в ADR.

> [!warning] Upgrades — это проект
> Kubernetes выпускает минорную версию примерно раз в 4 месяца, поддержка ~14 месяцев. Закладывай квартальное окно на апгрейд: deprecated API (`kubectl` + `pluto`/`kubent`), совместимость add-on'ов, Helm-чартов и PDB.

### 12. NetworkPolicy и Gateway API

**NetworkPolicy** — firewall на уровне pod'ов. По умолчанию в namespace разрешено всё; применяется, только если CNI поддерживает политики (Calico, Cilium, Azure NPM/Cilium, VPC CNI с включёнными network policies).

```yaml
# 1) default deny для namespace
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: { name: default-deny, namespace: shop }
spec: { podSelector: {}, policyTypes: [Ingress, Egress] }
---
# 2) orders-api принимает трафик только от gateway и ходит только в postgres + DNS
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: { name: orders-api, namespace: shop }
spec:
  podSelector: { matchLabels: { app: orders-api } }
  policyTypes: [Ingress, Egress]
  ingress:
    - from: [{ namespaceSelector: { matchLabels: { kubernetes.io/metadata.name: gateway } } }]
      ports: [{ port: 8080 }]
  egress:
    - to: [{ podSelector: { matchLabels: { app: postgres } } }]
      ports: [{ port: 5432 }]
    - to: [{ namespaceSelector: {}, podSelector: { matchLabels: { k8s-app: kube-dns } } }]
      ports: [{ port: 53, protocol: UDP }]
```

**Gateway API** — преемник Ingress: роли разделены (`GatewayClass` — провайдер, `Gateway` — платформа/listener'ы и TLS, `HTTPRoute`/`GRPCRoute` — команды приложений), есть веса для canary, header-matching, межнеймспейсные ссылки через `ReferenceGrant`. Ingress API заморожен, а **community-контроллер ingress-nginx выведен из эксплуатации в марте 2026** (нет релизов и security-фиксов) — новые проекты сразу на Gateway API (Envoy Gateway, NGINX Gateway Fabric, Cilium, Istio, AWS/Azure-контроллеры). Gateway API v1.5 (2026) перевёл в Standard, среди прочего, `ListenerSet`, `TLSRoute` и CORS-фильтр HTTPRoute.

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata: { name: orders, namespace: shop }
spec:
  parentRefs: [{ name: public-gw, namespace: gateway }]
  hostnames: ["api.shop.example"]
  rules:
    - matches: [{ path: { type: PathPrefix, value: /orders } }]
      backendRefs:
        - { name: orders-api,    port: 8080, weight: 90 }
        - { name: orders-api-v2, port: 8080, weight: 10 }   # canary 10%
```

Упражнение: включить в kind CNI с поддержкой политик (Calico/Cilium), применить default-deny и убедиться, что API перестал ходить в Redis; открыть только нужное. Поставить Envoy Gateway, перевести мини-проект с Ingress на `HTTPRoute`, сделать canary 90/10.

> [!warning] Забытый DNS в egress
> Default-deny на egress без правила на kube-dns ломает всё «таинственно»: таймауты резолва, а не отказ соединения.

### 💡 Архитектор-угол

- Kubernetes оправдан, когда сервисов много и есть platform-команда; для 1–3 .NET-сервисов агентства App Service / ECS / Container Apps дешевле в эксплуатации. Зафиксируй критерии в ADR.
- Принимая кластер, архитектор отвечает на пять вопросов: как упаковываем (Helm/Kustomize), кто деплоит (GitOps или CI), как масштабируемся (HPA/KEDA + ноды), как изолируем (namespaces, NetworkPolicy, identity), как обновляемся (upgrade-календарь).

## Готовность после курса

Можешь объяснить reconciliation, Pod/Deployment/Service, конфигурацию, probes, requests/limits, rollout/rollback и диагностировать типовой Pod, который не стартует или не получает трафик.

После продвинутого трека: упаковать сервис в Kustomize/Helm, настроить HPA/KEDA, развернуть через Argo CD/Flux, обосновать выбор EKS vs AKS и закрыть namespace NetworkPolicy с выходом через Gateway API.

## Официальные материалы

- [Kubernetes Concepts](https://kubernetes.io/docs/concepts/)
- [Workloads](https://kubernetes.io/docs/concepts/workloads/)
- [Services and networking](https://kubernetes.io/docs/concepts/services-networking/service/)
- [Configuration](https://kubernetes.io/docs/concepts/configuration/)
- [Learn Kubernetes Basics](https://kubernetes.io/docs/tutorials/kubernetes-basics/)
- [Helm](https://helm.sh/docs/) · [Kustomize](https://kubectl.docs.kubernetes.io/references/kustomize/)
- [HPA](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/) · [KEDA](https://keda.sh/docs/)
- [Gateway API](https://gateway-api.sigs.k8s.io/) · [Ingress NGINX retirement](https://kubernetes.io/blog/2025/11/11/ingress-nginx-retirement/)
- [Network Policies](https://kubernetes.io/docs/concepts/services-networking/network-policies/)
- [EKS Auto Mode](https://docs.aws.amazon.com/eks/latest/userguide/automode.html) · [AKS Automatic](https://learn.microsoft.com/azure/aks/intro-aks-automatic)
