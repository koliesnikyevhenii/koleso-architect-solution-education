# Caching Interview Questions — Senior / Lead / Solution Architect

> [!summary]
> Отвечай через требования к свежести и отказу, затем сравнивай варианты и называй цену выбранной гарантии. Формулировки ниже — каркас ответа, не заучиваемые определения.

## Основы и архитектура

### 1. Когда кэш действительно нужен?

Когда измерения показывают, что повторяемое чтение дороже, чем lookup/serialization/cache maintenance, и системе подходит определённая степень устаревания. Сначала baseline latency, source load, request distribution и cost; иначе кэш лишь добавит второй путь отказа.

### 2. Объясните Cache-Aside.

Приложение читает cache, при miss загружает source, затем устанавливает value с TTL. Запись обычно идёт в БД с последующей invalidation/update cache. Просто внедрять, но возможны stampede, stale values и race между DB commit и invalidation.

### 3. Cache-Aside или Read-Through?

В Cache-Aside orchestration находится в приложении; в Read-Through сам cache/provider загружает value из source. Read-Through упрощает callers, но требует интеграции и не решает автоматически invalidation/consistency. Выбор зависит от того, где команда хочет держать policy.

### 4. Write-Through и Write-Behind — trade-offs?

Write-Through синхронно обновляет cache и source, повышая write latency и риск partial failure. Write-Behind отвечает раньше и пишет в source позже, но требует durable queue, retry, idempotency, replay и reconciliation; без этого можно потерять подтверждённую запись.

### 5. Что такое L1/L2?

L1 — локальная память процесса; быстрый, но отдельный у каждой реплики. L2 — shared distributed cache, например Redis; сетевой hop и единая точка нагрузки/отказа. Требуются правила freshness и peer invalidation, иначе узлы могут отдавать разные значения.

### 6. Cache stampede vs penetration vs avalanche?

Stampede — много запросов одновременно пересчитывают один/несколько истёкших ключей. Penetration — запросы к отсутствующим значениям постоянно обходят cache. Avalanche — массовое истечение ключей или массовая недоступность cache. Меры различаются: coalescing/stale, negative cache/validation, jitter/bulkhead соответственно.

### 7. Что делает request coalescing?

Объединяет одновременно выполняемые загрузки одного ключа, чтобы один caller выполнил factory, остальные дождались результата. Локальная реализация защищает только process. Cross-node coordination требует отдельной подтверждённой механики и добавляет latency/сложность.

### 8. Когда stale-while-revalidate безопасен?

Когда бизнес допускает ограниченную устарелость: публичный каталог, не критичный справочник. Нужны max stale age, фоновой refresh с ограничением параллелизма и наблюдение. Для баланса, доступа/прав и иных чувствительных данных stale может быть недопустим.

### 9. Что такое stale-if-error?

Вернуть последнее сохранённое значение при ошибке или timeout источника в рамках max stale age. Это политика доступности против свежести, не универсальное поведение. Укажите, какая ошибка включает fallback и как показать/логировать деградацию.

### 10. Зачем TTL jitter?

Случайная добавка/вариация TTL снижает вероятность массового истечения ключей в один момент. Она не предотвращает stampede по одному hot key и не заменяет coalescing, source rate limits или stale policy.

### 11. Как проектировать invalidation?

Уточнить write path, key/tag dependencies, replicas и допустимое окно stale. Варианты: remove/update, versioned keys, tags, outbox/event. При сбое между DB commit и invalidation возможна stale копия; transactional outbox или version check закрывают gap лучше, чем надежда на два сетевых вызова.

### 12. Redis Backplane обеспечивает строгую согласованность?

Нет. Это механизм уведомления/инвалидации между процессами; Redis Pub/Sub не является durable log. При потере соединения node может пропустить сообщение. Сочетайте backplane с ограниченным L1 TTL/versioning и определённым stale SLO.

### 13. Когда нужен distributed lock при заполнении cache?

Когда source дорогой, горячий ключ вызывает перегрузку и локального coalescing/stale не хватает. Нужны уникальный owner token, bounded lease, compare-and-delete, timeout и восстановление. Lock сам по себе не обеспечивает транзакционную корректность и может создать bottleneck.

### 14. Как оценить cache consistency?

Назвать source of truth, порядок write/invalidation, максимально допустимый stale age, propagation SLO и поведение при потере сообщения/Redis. Для строгих требований читать authoritative store либо применять versioning/transactional coordination. Термин eventual consistency должен иметь численную границу.

## .NET APIs and libraries

### 15. `IMemoryCache` или `IDistributedCache`?

IMemoryCache хранит объекты в RAM одного процесса с минимумом overhead. IDistributedCache — async byte-oriented API поверх удаленного shared store и требует сериализации. Выбираю IMemoryCache для локальных ограниченных данных, IDistributedCache для межпроцессного обмена; оба требуют TTL/key policy.

### 16. Что даёт HybridCache поверх этих интерфейсов?

Unified API для L1/L2, factory-based GetOrCreate, configurable serialization, tags и stampede protection внутри одного экземпляра. Он не превращает shared Redis в cross-process single-flight и не инвалидирует автоматически peer L1. Это важный trade-off в трех репликах.

### 17. Как HybridCache ведёт себя без Redis?

Он продолжает предоставлять in-process cache и local stampede protection, но данные не разделяются между серверами. Нельзя предполагать persistence/shared cache. При Redis outage точное поведение зависит от L1 hit, timeouts и конфигурации; его нужно проверить fault test.

### 18. В чём внутренняя модель StackExchange.Redis?

Долгоживущий thread-safe `ConnectionMultiplexer` управляет сетевыми соединениями и multiplexing команд. Его переиспользуют на процесс, не создают на каждый запрос. `IDatabase` — легковесный facade для commands. Над ним приложение задаёт cache policy, serialization и failure semantics.

### 19. Почему Redis client retry может быть опасен?

После network timeout клиент не всегда знает, исполнилась ли команда на сервере. Повтор `INCR` может удвоить эффект, а повтор `SET` часто идемпотентен только при одинаковом payload/key semantics. Проектировать команды с идемпотентностью, request IDs или проверяемыми результатами.

### 20. FusionCache или HybridCache?

HybridCache — встроенный/официальный unified API с L1/L2, локальным coalescing, tags и serialization. FusionCache добавляет документированные resiliency возможности вроде fail-safe, factory/distributed timeouts, eager refresh и optional backplane. Если нужны эти функции и команда согласна на зависимость/настройки — FusionCache; если хватает базовой модели — HybridCache. Сверять версии и поведение.

### 21. Объясните FusionCache fail-safe.

При временной проблеме factory/cache можно вернуть expired value в настроенном окне, а refresh завершить позже по policy. Это снижает outage impact, но увеличивает stale window. Нужны max duration, сигнализация fallback и проверка, что конкретный endpoint допускает stale.

### 22. Soft vs hard timeout в FusionCache?

Soft timeout позволяет предпочесть expired fallback, пока обновление продолжится согласно библиотеке/config. Hard timeout ограничивает ожидание и приводит к timeout exception/error path. Настраивать отдельно factory/source и distributed cache timeout; hard timeout не должен скрывать cancellation/неограниченную работу.

### 23. Что даёт FusionCache eager refresh?

Попытка обновить значение до expiry, чтобы следующему читателю не встретить холодный miss. Цена — дополнительные source calls и фоновые операции. Измерить refresh rate, ограничить конкуренцию и проверить поведение при постоянной ошибке источника.

### 24. Как работают cache tags?

Группируют keys для batch invalidation, удобны для связанных сущностей. Механизм и coherence между узлами зависят от библиотеки/backplane/version. Проверить в multi-node тесте; без peer notification локальные записи могут оставаться до expiry.

### 25. Как выбирать сериализацию?

Оценить payload size, CPU/allocations, compatibility across rolling deployment, schema evolution, security и cross-language needs. System.Text.Json часто достаточен, но его wire format/versioning нужно тестировать. Не кэшировать tracked EF entities/proxies; сериализовать stable DTO и версионировать key/schema.

## Архитектурные сценарии

### 26. Каталог, три API replicas, Redis и stale окно 60 секунд. Что предложите?

Cache-aside через hybrid L1/L2, TTL L2, более короткий L1 TTL или invalidation backplane; source of truth — SQL. При update — commit + outbox event, обновить/инвалидировать cache и search projection. Метрики propagation lag и тест при потере сообщения. Stale budget явно ограничен минутой.

### 27. Профиль пользователя обновился, соседняя replica показывает старое значение. Диагностика?

Проверить, read был L1/L2/DB, key version, invalidation event delivery, backplane connection и timing update-vs-read. Временно снизить L1 TTL или читать authoritative version. Исправление — outbox/backplane/version strategy по требованиям, не просто увеличить Redis timeout.

### 28. Redis недоступен: fail-open или fail-closed?

Для best-effort cache обычно fail-open к source только если DB выдержит fallback load; добавить timeout, circuit/bulkhead, coalescing и load shedding. Если Redis хранит критичное состояние, это уже не просто cache и политика иная. Оценить cascading failure перед выбором.

### 29. DB медленная, но старые данные допустимы до 5 минут. Что настроить?

Сохранить last-known-good, stale-if-error/fail-safe max age 5 минут, soft timeout меньше request budget и фоновой refresh с coalescing. После 5 минут вернуть контролируемую ошибку, не выдавать бесконечно старое значение. Дашборд stale responses и source failure.

### 30. Поиск в Elasticsearch и detail в SQL: можно ли кэшировать один ответ?

Можно, но определить источник истины и задержку search projection. Результат поиска может содержать старую версию entity; при выдаче детали сверять version/updatedAt или принимать eventual consistency. При недоступности ES не делать безлимитный full scan SQL как fallback.

### 31. Write-behind нужен для записи заказов ради низкой latency?

Только если есть durable queue/log, подтверждение после надёжной фиксации события, idempotent consumer, retry/DLQ и reconciliation. In-memory cache write-behind может потерять подтвержденные заказы при падении процесса; для финансовых транзакций обычно не подходит.

### 32. Как провести 1000 concurrent miss эксперимент?

Раздельно запустить один process и три replicas; синхронный cold key, source call counter, разная нагрузка hot/cold keys. Записать P50/P95/P99, throughput, source calls, errors, Redis/DB load. Сравнить local coalescing, distributed lock/backplane и stale serving.

### 33. Что сравнить в k6 и BenchmarkDotNet?

k6 — end-to-end HTTP, нагрузка, p95/p99, throughput, отказные режимы. BenchmarkDotNet — микрооперации в контролируемом процессе: serializer, key building, local lookup, allocations. Нельзя делать вывод о Redis network latency по in-process microbenchmark.

### 34. Как инструментировать cache без высокой cardinality?

Counters для hit/miss/factory/error по cache layer и operation type; histograms duration/bytes. Не добавлять raw cache key/user ID в metric labels. Traces могут содержать безопасный hashed/controlled attribute с sampling, logs — ключи только после privacy review.

### 35. Как доказать, что кэш ускорил систему?

Сравнить baseline и варианты на одинаковом hardware/data/request mix, warm/cold states, достаточной длительности и повторениях. Сопоставить tail latency, throughput, DB load, memory, network и errors. Учитывать экономический и consistency cost; прогнать failure tests, а не только happy-path hit.

## TODO для подготовки

- [ ] Проговорить вопросы 1–14 без заметок.
- [ ] Провести mock design interview по вопросам 26–31.
- [ ] Для вопросов 32–35 показать результаты лабораторной.
- [ ] Обновить ответы после проверки версий package/API.
