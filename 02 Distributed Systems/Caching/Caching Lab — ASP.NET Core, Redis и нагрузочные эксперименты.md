# Caching Lab — ASP.NET Core, Redis и нагрузочные эксперименты

> [!summary]
> Один API и один набор данных сравнивают five paths: без cache, IMemoryCache, Redis через IDistributedCache, HybridCache + Redis, FusionCache + Redis. Инфраструктура должна позволять повторить эксперимент и отделять эффект кэша от шума окружения.

## Архитектура проекта

```mermaid
flowchart TB
  K6[k6 load generator] --> LB[HTTP entrypoint]
  LB --> A1[API replica 1]
  LB --> A2[API replica 2]
  LB --> A3[API replica 3]
  A1 --> SQL[(PostgreSQL or SQL Server)]
  A2 --> ES[(Elasticsearch search projection)]
  A3 --> Redis[(Redis L2 and backplane)]
  A1 --> OTEL[OpenTelemetry collector]
  A2 --> OTEL
  A3 --> OTEL
  OTEL --> Telemetry[Trace metrics logs backend]
```

В локальном Compose reverse proxy может распределять запросы между тремя replicas. Для устойчивых health checks/rolling replacement лучше Kubernetes, но цель этой лабораторной — кэширование, а не воспроизведение production orchestrator.

## Этап 0 — зафиксировать версии и SLO

- [ ] Выбрать актуальный доступный .NET 11 SDK/runtime; записать SDK, package versions и image tags в README.
- [ ] Проверить, что версии `Microsoft.Extensions.Caching.Hybrid`, FusionCache, Redis provider, EF Core provider и Elasticsearch client совместимы.
- [ ] Выбрать PostgreSQL или SQL Server и заморозить вариант на все сравнения.
- [ ] Определить baseline: concurrency, request distribution, payload size, warm-up duration, test duration, timeouts.
- [ ] Задать acceptable freshness / stale window и поведение каждого endpoint при зависимости down.

## Этап 1 — сервисы и данные

Сделай Product API с `GET /products/{id}`, `PUT /products/{id}` и `/search`. SQL — источник истины. Elasticsearch — асинхронно/явно обновляемая поисковая проекция; при изменении модели сохраняй outbox/event либо отдельно документируй eventual consistency.

Redis содержит кэшируемые DTO. Ключи versioned, например `catalog:v1:product:{id}`. Раздели search result и product detail keys. Seed достаточно большой и воспроизводимый; включи стабильный распределённый запрос, горячие ключи и равномерное распределение.

## Этап 2 — варианты реализации

Один interface/application service, переключаемая реализация конфигурацией/DI:

1. **No cache:** SQL call на каждый detail request.
2. **IMemoryCache:** per-replica local cache; тест подтвердит, что warm-up каждой реплики различается.
3. **IDistributedCache + Redis:** явный get/deserialize/miss/factory/serialize/set; cache-aside.
4. **HybridCache + Redis:** L1 + L2 + GetOrCreateAsync; tags и serializer только по проверенной API версии.
5. **FusionCache + Redis:** L1/L2, настроенные fail-safe/timeouts/eager refresh/backplane по конкретной версии.

Не смешивай отличающиеся TTL или payload между вариантами. Отдельно сравни `L1 LocalCacheExpiration` и общий L2 expiration там, где API позволяет.

## Этап 3 — Docker Compose и 3 реплики

Сервисы: API x3, SQL, Redis, Elasticsearch, reverse proxy, OpenTelemetry Collector и backend визуализации. Сделай health/readiness checks, resource limits для тестового стабильного окружения, named volume для SQL/ES данных, internal network и health-aware startup.

- [ ] API replicas имеют разные instance IDs и `/health` включает идентификатор реплики в response/header для диагностики.
- [ ] Не публиковать Redis/SQL/ES наружу без необходимости.
- [ ] Не хранить секреты в compose-файле, коммитимом в git.
- [ ] Добавить команды reset/seed/run/warmup/stop.

## Этап 4 — OpenTelemetry

Экспортируй traces, metrics и logs. Добавь spans для handler → cache layer → Redis/DB/ES. Для каждой реализации собирай hit/miss, factory duration, source calls, serialization duration/bytes, Redis errors/timeouts, invalidation lag, background refresh outcome.

Не ставь cache key, user ID или поисковую фразу в metric labels: высокая cardinality и персональные данные. Для key-level анализа используй sampling/hashed trace attributes только при наличии privacy review.

## Этап 5 — контролируемые эксперименты

| Тест | Шаги | Проверяемое ожидание |
|---|---|---|
| 1000 concurrent requests на cold key | Очистить key/L1, синхронно стартовать 1000 callers на hot key | Сколько раз вызван source factory на одной реплике и на всех трёх; ожидания различаются по библиотеке |
| Искусственная задержка source | Добавить configurable 200/1000 ms delay | p95/p99, coalescing, timeout и stale behavior |
| Redis off | Остановить Redis после warm-up и также до запроса | L1 hit может выжить; L1 miss/factory зависит от API, timeout и fallback policy |
| Elasticsearch off | Остановить ES; тестировать отдельно `/search` и detail API | Search деградирует по контракту; DB detail/cache продолжают независимо |
| DB off | Остановить SQL после warm-up; запросить fresh и expired key | Fresh hit возможен; fail-safe только если настроен; cache miss не должен зависать бесконечно |
| TTL expiry | TTL очень короткий; синхронизировать нагрузку на expiry | Измерить stampede; сравнить no jitter / jitter / stale refresh |
| Invalidation между replicas | PUT через node A, следом читать через B и C | Измерить propagation lag; отдельные L1 не считать автоматически coherent |
| Background refresh | FusionCache eager refresh/soft timeout, настроить slow factory | Проверить ответ stale/fresh, число background work, ошибки и завершение при shutdown |
| Consistency | Версия/updatedAt в БД и cache; параллельные reads/writes | Сколько времени и на каких replicas видна старая версия; определить SLO |
| Cache avalanche | Одновременно истечь большой группе ключей | DB concurrency, queueing, error rate; сравнить jitter и ограничение refresh |

Для «1000 одновременных запросов» не ограничивайся одним инструментом. Сначала проверяй локальную координацию внутри одного процесса, затем через load balancer на 3 replicas. Это разные эксперименты.

## Этап 6 — k6 и метрики

k6 для HTTP нагрузочных профилей: smoke → warm-cache steady state → cold-key burst → mixed hot/cold distribution → failure injection. Фиксируй параметры теста, окружение, commit SHA, warmup и количество ошибок. Используй threshold только после baseline.

Собирать:

| Метрика | Метод |
|---|---|
| P50/P95/P99 latency | k6 response time и server-side spans |
| Throughput | requests/second и completed iterations |
| Cache Hit Ratio | hit / (hit + miss) раздельно L1/L2 и по реализации |
| Memory Consumption | память API процесса, Redis used_memory, container RSS |
| Network Traffic | bytes in/out API↔Redis и общий сетевой egress |
| Database Load | запросы/сек, connections, CPU, duration, rows read |
| Error Rate | HTTP errors + exceptions/timeouts отдельным разрезом |

## Этап 7 — BenchmarkDotNet

BenchmarkDotNet отвечает за microbenchmarks, а не за end-to-end distributed Redis latency. Измерь key construction, serializer/deserializer, DTO size, local cache hit, allocation, optional compression. В отдельном integration benchmark можно измерить Redis, но опиши network/host variance и не выдавай это за стабильный in-process benchmark.

## Анализ результатов и deliverables

- [ ] Таблица результатов для каждого варианта и сценария.
- [ ] Графики P50/P95/P99, throughput, source calls и error rate.
- [ ] Разделить cold-start, steady-state, Redis L2 hit и L1 hit.
- [ ] Записать CPU/RAM, Redis/DB resources и network traffic; сравнивать только при одинаковом окружении.
- [ ] ADR: выбранная библиотека и зачем; отказные режимы, stale budget, invalidation strategy, cost/operational complexity.
- [ ] Краткая защита дизайна на 10 минут как Solution Architect.

## TODO

- [ ] Реализовать варианты 1–5 под одним контрактом.
- [ ] Собрать Compose окружение с тремя replicas и telemetry.
- [ ] Выполнить failure matrix и нагрузочные профили k6.
- [ ] Выполнить BenchmarkDotNet для serializer/local hit.
- [ ] Опубликовать reproducible results и ADR в vault/repo.

## Источники

- [OpenTelemetry .NET](https://opentelemetry.io/docs/languages/dotnet/)
- [k6 documentation](https://grafana.com/docs/k6/latest/)
- [BenchmarkDotNet](https://benchmarkdotnet.org/)
- [Elasticsearch docs](https://www.elastic.co/docs/)
- [Redis docs](https://redis.io/docs/)
