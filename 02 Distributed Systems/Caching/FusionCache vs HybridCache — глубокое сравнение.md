# FusionCache vs HybridCache — глубокое сравнение

> [!summary]
> Оба решения умеют L1/L2 и упрощают кэширование, но FusionCache делает акцент на resiliency-функциях и optional backplane; HybridCache — на встроенном Microsoft API, unified access, tags, serialization и локальной stampede protection. Проверяй детали по фактически закреплённой версии пакета.

## Подтверждённые возможности на момент составления

| Возможность | FusionCache | Microsoft HybridCache |
|---|---|---|
| L1 memory + L2 через `IDistributedCache` | Да | Да; primary in-process, optional secondary distributed |
| Stampede protection | Да; проект заявляет local и distributed protection; изучить конкретный provider/backplane/version config | Да для параллельных callers внутри одного HybridCache instance; документация явно ограничивает координацию одной инстанцией |
| Fail-safe от expired value | Да, настраивается | Не заявлять как встроенную возможность без подтверждения конкретной версии |
| Factory soft/hard timeouts | Да | Не заявлять как FusionCache-style feature без подтверждения |
| Distributed cache soft/hard timeouts, background distributed operations | Документированы FusionCache | Нет эквивалентной гарантии в текущей документации HybridCache |
| Eager refresh | Да | Не заявлять как встроенную возможность без подтверждения |
| Backplane для узлов | Optional backplane; Redis implementation доступна в проекте | Нет автоматической L1 synchronization/backplane; remote remove/tag invalidation не чистит прочие узлы L1 автоматически |
| Tag invalidation | Да; документация предупреждает про coherence без backplane | Да; invalidation L1 текущего узла и secondary store не означает clearing peer L1 |
| Serialization | Типизированные serializers/integration зависят от пакетов | Configurable; default JSON для большинства типов, string/byte[] special handling в docs |
| OpenTelemetry | Проект заявляет observability через OpenTelemetry; проверить экспортируемые activities/metrics для используемой версии | Интеграция/diagnostics проверять по текущему API и instrumentations; не обещать FusionCache-equivalent telemetry |

**Ограничение сравнения:** package versions evolve; это архитектурное сравнение по official docs/repositories, не утверждение, что каждая функция включена по умолчанию или идентична между релизами.

## FusionCache: внутренний путь запроса

1. Проверяет локальный memory cache L1.
2. На miss/expired пытается получить L2 через настроенный `IDistributedCache`.
3. Если значение не найдено, вызывает factory для source of truth.
4. Защищает одновременное выполнение factory; в multi-node сценарии проект поддерживает distributed stampede protection, детали зависят от настроек.
5. Заполняет кэш и по backplane может разослать уведомление узлам об изменении/инвалидации.

```mermaid
sequenceDiagram
  participant C as Client
  participant A as API node A
  participant L as L1 memory
  participant R as Redis L2
  participant D as Data source
  participant B as Redis backplane
  participant P as API node B
  C->>A: GetOrSet(key)
  A->>L: lookup
  L-->>A: miss
  A->>R: lookup
  R-->>A: miss
  A->>D: factory
  D-->>A: value
  A->>R: write L2
  A->>L: write L1
  A->>B: publish invalidation/update notice
  B-->>P: notification
  P->>P: invalidate/update local entry
```

## FusionCache: углублённые темы

### L1, L2 и сериализация

- L1 хранит локальные значения для быстрого доступа; каждая реплика имеет собственную копию.
- L2 — любой настроенный `IDistributedCache`, например Redis; на сетевом пути возможны timeout/serialization errors.
- Реши сериализацию по типам, совместимость схемы при rolling deployment, payload size, compression/CPU cost и версионирование cache key.
- Не сериализуй EF tracked entities/lazy proxies; используй DTO/record snapshots.

### Fail-Safe, soft/hard timeouts

- **Fail-Safe:** если обновление временно не удалось, вернуть сохранённое expired значение в рамках настроенного fail-safe max duration. Это выбор по freshness contract, не бесплатная гарантия.
- **Factory soft timeout:** при stale fallback допускает вернуть устаревшее значение, а обновление продолжить в фоне.
- **Factory hard timeout:** прекращает ожидание и сигнализирует timeout/error даже когда stale нет; вызывающий слой должен определить ответ.
- **Distributed cache soft/hard timeout:** защищает от медленного Redis. Настрой отдельно от factory/source timeout.
- Проверяй cancellation, ограничение фоновых операций и поведение при shutdown; не делай сетевой вызов бесконтрольным fire-and-forget.

### Eager refresh и background operations

Eager refresh начинает обновление ближе к expiry при чтении, чтобы сократить cold miss. Фоновая distributed write/invalidation может снизить latency, но создаёт временное окно рассинхронизации. Задай максимальное число фоновых задач, retry/backoff и наблюдение за ошибками.

### Factory delegates и stampede

Factory должна быть async, использовать cancellation token и обращаться к одному source of truth. Передавай переменные через state overload/закрытие без захвата request-scoped объектов в долгоживущую background операцию. Проверь границы coalescing: локально против distributed и один ключ против разных ключей.

### Redis Backplane и согласованность

Backplane рассылает сообщения между cache nodes. Он помогает синхронизировать локальные копии/операции invalidation, но Redis Pub/Sub не является долговечной очередью: недоступный узел может пропустить notification. Поэтому оставь короткий L1 TTL, версионирование или иной механизм ограничения stale reads; backplane — не строгая консистентность и не транзакция с SQL.

### Tag-Based Invalidation

Tags дают групповую invalidation. Уточни семантику используемой версии и backplane. В документации FusionCache отмечено, что без backplane узлы могут оставаться incoherent до expiry. Тестируй удаление по tag при нескольких репликах и потере сообщения.

### Когда FusionCache

Бери, когда нужны fail-safe, явные soft/hard timeouts, eager refresh, backplane и richer resiliency controls, а команде приемлема дополнительная зависимость и её операционная/версионная поверхность.

## HybridCache: ориентир сравнения

HybridCache встроен как Microsoft.Extensions caching API и поддерживает in-process primary + optional `IDistributedCache` secondary, stampede protection на одном экземпляре, configurable serialization и tags. Документация предупреждает, что координация factory между несколькими экземплярами не обеспечивается общей Redis L2; peer L1 invalidation также не гарантируется.

Выбирай его, если достаточно встроенной модели и простой интеграции. Для stale-if-error, refresh-ahead или межузловой invalidation добавь явно поддерживаемый механизм или выбери библиотеку с подтверждёнными функциями.

## Поведение при отказах: матрица

| Redis | Source DB | Elasticsearch | Что должно произойти |
|---|---|---|---|
| доступен | доступна | доступен | L1/L2 hit; полный miss грузит DB, поиск идёт в ES |
| недоступен | доступна | доступен | Ограниченный timeout; L1 hit может обслужить; miss — политика fallback к DB, без бесконечных ретраев |
| доступен | недоступна | доступен | Свежий cache hit возможен; expired value — fail-safe только если настроен и допустим; поиск ES не гарантирует актуальную detail запись |
| доступен | доступна | недоступен | DB-backed detail endpoint продолжает; search endpoint деградирует/ошибка согласно контракту, не подменять ES произвольным scan БД |
| недоступен | недоступна | недоступен | Только валидный stale cache в пределах max age; иначе контролируемая ошибка/503 |

## TODO

- [ ] Прочитать official FusionCache README и docs: timeouts, fail-safe, tagging, backplane, eager refresh, OpenTelemetry.
- [ ] Записать зафиксированные package versions и проверить API snippets на них.
- [ ] Провести multi-node тест: изменить key на node A, считать с node B.
- [ ] Уронить Redis/backplane во время invalidation и измерить stale window.
- [ ] Сравнить HybridCache и FusionCache на одном API контракте.

## Официальные источники

- [FusionCache GitHub](https://github.com/ZiggyCreatures/FusionCache)
- [FusionCache timeouts](https://github.com/ZiggyCreatures/FusionCache/blob/main/docs/Timeouts.md)
- [FusionCache tagging](https://github.com/ZiggyCreatures/FusionCache/blob/main/docs/Tagging.md)
- [Microsoft HybridCache](https://learn.microsoft.com/aspnet/core/performance/caching/hybrid)
- [Caching overview](https://learn.microsoft.com/aspnet/core/performance/caching/overview)
