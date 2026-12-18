# Modern Caching Architecture in .NET 11 — Dashboard

> [!summary] Цель
> Научиться проектировать и измерять кэширование в .NET: от простого cache-aside до L1/L2 с Redis, FusionCache и HybridCache; понимать согласованность, отказоустойчивость и цену каждой гарантии.

**Целевая аудитория:** Senior/Lead .NET разработчик. **Оценка:** 5 недель, 25–35 часов. Это расширение существующего [[Redis — обучающий гайд]], а не отдельный курс Redis с нуля.

## Карта раздела

- [[Caching Patterns — архитектура и согласованность]]
- [[.NET Caching APIs — IMemoryCache, IDistributedCache, HybridCache, StackExchange.Redis]]
- [[FusionCache vs HybridCache — глубокое сравнение]]
- [[Caching Lab — ASP.NET Core, Redis и нагрузочные эксперименты]]
- [[Caching Interview Questions — Senior Lead Architect]]
- [[Redis — обучающий гайд]]

## Порядок прохождения

| Неделя | Темы | Практический результат |
|---|---|---|
| 1 | Cache patterns, TTL, invalidation, consistency, cache failure modes | ADR выбора стратегии для Product Catalog |
| 2 | IMemoryCache, IDistributedCache, Redis client internals | Одинаковый сценарий через локальный и distributed API |
| 3 | HybridCache и FusionCache, сериализация, backplane, fail-safe | Сравнительная таблица и два рабочих адаптера |
| 4 | Три реплики, Docker Compose, OpenTelemetry, отказы и инвалидация | Повторяемый resilience-lab |
| 5 | k6, BenchmarkDotNet, анализ результатов, интервью | Отчёт с графиками/таблицей и устная защита trade-offs |

## Контроль прогресса

- [ ] Объяснить Cache-Aside, Read-Through, Write-Through и Write-Behind.
- [ ] Отличить stampede, penetration и avalanche; предложить разные меры.
- [ ] Описать L1/L2, локальную stampede protection и межузловую инвалидацию.
- [ ] Выбрать TTL, jitter, stale policy и write consistency для конкретной бизнес-операции.
- [ ] Объяснить внутренние границы IMemoryCache, IDistributedCache, HybridCache, FusionCache и StackExchange.Redis.
- [ ] Провести fault-injection для Redis, Elasticsearch, БД и медленного источника.
- [ ] Снять P50/P95/P99, throughput, hit ratio, память, сетевой трафик, нагрузку БД и ошибки.
- [ ] Ответить минимум на 25 вопросов в [[Caching Interview Questions — Senior Lead Architect]].

## Результат

Ты должен уметь предложить стратегию кеширования с явными freshness и failure guarantees, оценить эффект и объяснить, что будет при промахе, истечении, инвалидации и отказе каждого слоя.

> [!important] Версии и подтверждение возможностей
> Названия API и behavior сверяй с документацией для выбранных package/runtime versions перед лабораторной. В частности, HybridCache и FusionCache имеют разные гарантии при нескольких процессах: наличие Redis само по себе не синхронизирует локальные L1-кэши.

## Первичные источники

- [ASP.NET Core caching overview](https://learn.microsoft.com/aspnet/core/performance/caching/overview)
- [HybridCache](https://learn.microsoft.com/aspnet/core/performance/caching/hybrid)
- [FusionCache repository and docs](https://github.com/ZiggyCreatures/FusionCache)
- [StackExchange.Redis docs](https://github.com/StackExchange/StackExchange.Redis/tree/main/docs)
- [Redis docs](https://redis.io/docs/)
- [OpenTelemetry docs](https://opentelemetry.io/docs/)
- [k6 docs](https://grafana.com/docs/k6/latest/)
- [BenchmarkDotNet](https://benchmarkdotnet.org/)
