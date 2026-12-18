# Elasticsearch — обучающий гайд

> [!summary] Коротко
> Elasticsearch — распределённый движок для поиска и аналитики. Он хранит документы в индексах и строит структуры, позволяющие быстро искать текст, фильтровать и агрегировать данные. В типичной системе это **производная поисковая проекция**, а не замена основной транзакционной БД.

## Связь с тем, что уже знакомо

В Umbraco ты мог настраивать Examine/Lucene через пакет. Это помогало получить поисковую функцию, но скрывало жизненный цикл кластера, mapping, анализ текста, API запросов и синхронизацию индекса. Elasticsearch развивает те же базовые идеи инвертированного индекса, но добавляет сетевой сервис, распределение шардов, реплики и REST API.

## Основные понятия

| Понятие | Простое объяснение |
|---|---|
| Document | JSON-запись, например товар или страница |
| Index | Логическая коллекция документов со схемой полей |
| Mapping | Типы полей и правила их индексирования |
| Analyzer | Разбивает и нормализует текст для поиска |
| Inverted index | Структура «слово → документы», ускоряющая полнотекстовый поиск |
| Shard | Часть индекса; распределяется по узлам |
| Replica | Копия шарда для доступности и дополнительного чтения |
| Refresh | Делает недавно записанные данные видимыми поиску; это near-real-time, не мгновенная транзакционная видимость |

## Что важно понять до кода

### `text` и `keyword`

- `text` анализируется на токены и подходит для полнотекстового поиска.
- `keyword` хранит значение целиком и подходит для точного совпадения, сортировки и агрегаций: статус, slug, код категории.
- Неправильный mapping часто выглядит как «поиск почти работает»: точное значение разбивается на части или текст нельзя агрегировать как ожидалось.

### Запросы

- `match` — полнотекстовый поиск с анализом запроса.
- `term` — точное значение; обычно по `keyword`, числовым и boolean полям.
- `bool` объединяет `must`, `should`, `filter`, `must_not`.
- `filter` отвечает за включение/исключение и не влияет на релевантность так же, как scoring-клаузы.
- Aggregations считают фасеты, распределения и сводные показатели.

### Релевантность

Результат не просто «совпадает/не совпадает»: поисковая система рассчитывает score. Для хорошего поиска нужно проверить анализатор, поля, веса, фильтры, сортировку и реальные пользовательские запросы. Не лечи плохую релевантность только увеличением количества шардов.

## Лабораторный трек

### 1. Запусти локальный узел

Выбери актуальный официальный quickstart или локальный Docker-вариант. Для учебного стенда используй одну ноду и тестовые данные. Не открывай Elasticsearch наружу без аутентификации и сетевых ограничений.

Проверь доступность API, создай API key/учётные данные, затем через Kibana Dev Tools или HTTP запросы создай индекс `products`.

### 2. Создай mapping каталога

Поля: `id` (keyword), `name` (text с подполем keyword), `description` (text), `category` (keyword), `price` (scaled_float либо числовой тип), `isAvailable` (boolean), `updatedAt` (date).

Загрузи не менее 20 придуманных товаров через Bulk API. Проверь, что повторная отправка с тем же идентификатором обновляет документ ожидаемым образом.

### 3. Напиши запросы

1. Найди товары по словам в названии и описании.
2. Добавь фильтр категории и доступности.
3. Отсортируй по цене и дате.
4. Посчитай число товаров по категориям.
5. Добавь пагинацию; посмотри, почему глубокая `from/size` пагинация дорога и где нужен `search_after`.
6. Проверь нечувствительность к регистру, stemming/синонимы и язык данных на наборе реальных слов.

### 4. Подключи .NET

Сделай небольшой `IProductSearch` адаптер и endpoint поиска. Изолируй клиент за интерфейсом, задавай timeout, передавай cancellation token и логируй идентификатор запроса, но не весь пользовательский текст без необходимости. Используй официальный .NET client, совместимый с выбранной версией Elasticsearch; не копируй примеры для старого NEST без проверки совместимости.

### 5. Реши задачу синхронизации

Источник истины — основная БД. При изменении товара поисковый документ должен обновиться, но запись БД и запрос в Elasticsearch не образуют одну транзакцию. Разбери варианты: outbox + background worker, повторная доставка, полная переиндексация. Сделай обработчик идемпотентным.

### 6. Упражнение на эксплуатацию

- Посмотри health/cluster status и размер индекса.
- Сымитируй документ с неверным типом поля и прочитай ошибку.
- Создай новую версию индекса, переиндексируй данные, переключи alias.
- Объясни, почему удаление документа из БД должно отражаться в индексе.
- Объясни, что даст replica, а что — shard.

## Важные ограничения и ошибки

> [!warning] Не делай Elasticsearch единственным хранилищем бизнес-истины
> Поисковый индекс можно восстановить из источника. Его обновление может отставать, а схема/анализаторы меняются через создание нового индекса и переиндексацию.

- Не делай один индекс на каждый документ или пользователя без причины.
- Не используй `text` для всех полей по умолчанию.
- Не индексируй секреты и лишние персональные данные.
- Не считай «зелёный кластер» доказательством релевантного поиска.
- Для маленькой установки один шард может быть достаточен; множество крошечных шардов создаёт накладные расходы.
- Планируй timeout, retry с ограничением, dead-letter/ошибки индексации и метрики.

## Vector и hybrid search

> [!info] Дополнение 2026-12-18
> Для трека RAG ([[Этап 2 — RAG Engineer]]): Elasticsearch как векторное хранилище и гибридный поиск. Facts checked 2026-12-18 против elastic.co (retrievers, semantic_text GA) и форума Elastic (лицензия RRF); где не подтверждено — ⚠️. Сравнение с Postgres — в [[12 — pgvector vs vector store для RAG]].

### Зачем гибрид

Полнотекстовый поиск (BM25) хорошо находит точные термины: артикулы, коды ошибок, имена, редкие слова. Векторный (kNN по embeddings) — смысл: «как вернуть товар» найдёт «политика возврата». В RAG у каждого по отдельности есть провалы: вектор теряет точные идентификаторы, BM25 — перефразировки. **Hybrid search** объединяет оба списка; на практике это почти всегда лучше любого одного метода, а Elasticsearch умеет его в одном запросе.

```mermaid
flowchart LR
    Q[Запрос пользователя] --> E[Embedding модели]
    Q --> B[BM25: match по text]
    E --> K[kNN: HNSW по dense_vector]
    B --> F[RRF / linear fusion]
    K --> F
    F --> R[Top-k чанков → rerank → LLM]
```

### Основные понятия

| Понятие | Что это |
|---|---|
| `dense_vector` | Поле с вектором фиксированной размерности (`dims`), `similarity`: `cosine` / `dot_product` / `l2_norm`. Индексируется для kNN |
| HNSW | Граф приближённого поиска ближайших соседей (ANN): параметры `m`, `ef_construction`; на запросе — `num_candidates` |
| Квантование | `int8_hnsw`, `int4_hnsw`, `bbq_hnsw` — сжатие векторов в памяти ценой небольшой потери точности; в новых версиях дефолт уже квантованный ⚠️ сверь для своей версии |
| `knn` / knn retriever | Приближённый поиск `k` соседей с фильтром (pre-filter внутри HNSW) |
| `sparse_vector` + ELSER | «Learned sparse» модель Elastic: текст → взвешенные токены; семантика без dense-векторов, хорошо на английском ⚠️ для русского/иврита проверить качество |
| `semantic_text` | Поле, которое **само** режет текст на чанки и вызывает модель embeddings через inference endpoint при индексации и поиске. GA с 8.18 / 9.0 |
| Retrievers | Композиционный API поиска: `standard`, `knn`, `rrf`, `linear`, `text_similarity_reranker` |
| RRF | Reciprocal Rank Fusion: `score = Σ 1/(rank_constant + rank_i)` — смешивает **ранги**, а не несравнимые score |

> [!warning] Лицензия
> По ответу сотрудника Elastic на форуме (2025, версия 9.0.x), retrievers **RRF и linear** на self-managed требуют **Enterprise**-лицензии, хотя часть документации указывала иначе ⚠️ — проверь страницу subscriptions для своей версии. В Elastic Cloud / Serverless доступность зависит от тарифа. На Basic гибрид можно собрать в приложении: два запроса + RRF в коде.

### Mapping и запрос

```json
PUT /kb-chunks
{
  "mappings": {
    "properties": {
      "docId":     { "type": "keyword" },
      "tenantId":  { "type": "keyword" },
      "title":     { "type": "text" },
      "content":   { "type": "text", "analyzer": "standard" },
      "embedding": { "type": "dense_vector", "dims": 1024, "similarity": "cosine",
                     "index_options": { "type": "int8_hnsw" } },
      "updatedAt": { "type": "date" }
    }
  }
}
```

```json
POST /kb-chunks/_search
{
  "retriever": {
    "rrf": {
      "retrievers": [
        { "standard": { "query": { "bool": {
            "must":   { "multi_match": { "query": "ошибка E42 при оплате", "fields": ["title^2", "content"] } },
            "filter": { "term": { "tenantId": "t-17" } } } } } },
        { "knn": { "field": "embedding", "query_vector": [0.012, -0.08, "…"],
                   "k": 20, "num_candidates": 200,
                   "filter": { "term": { "tenantId": "t-17" } } } }
      ],
      "rank_window_size": 50,
      "rank_constant": 60
    }
  },
  "size": 8,
  "_source": ["docId", "title", "content"]
}
```

Вариант «всё внутри ES» — `semantic_text`: поле `"content_semantic": { "type": "semantic_text", "inference_id": "my-embeddings" }` + `copy_to` из `content`, поиск через `semantic`/`match` query. Плюс — не нужно считать embeddings в приложении; минус — модель и чанкинг становятся частью кластера (стоимость ML-нод или внешнего inference endpoint, меньше контроля над чанкингом). Какой inference endpoint используется по умолчанию (ELSER или модель Elastic Inference Service) — зависит от версии ⚠️.

### .NET: embeddings в приложении + гибридный запрос

```csharp
// Microsoft.Extensions.AI для embeddings (Claude embeddings не делает: Voyage / Bedrock Titan / Azure OpenAI / локальная модель)
public sealed class KbSearch(ElasticsearchClient es, IEmbeddingGenerator<string, Embedding<float>> embedder)
{
    public async Task<IReadOnlyList<KbHit>> SearchAsync(string tenantId, string question, CancellationToken ct)
    {
        var vector = (await embedder.GenerateAsync([question], cancellationToken: ct))[0].Vector.ToArray();

        var body = new
        {
            retriever = new
            {
                rrf = new
                {
                    retrievers = new object[]
                    {
                        new { standard = new { query = new { @bool = new {
                            must = new { multi_match = new { query = question, fields = new[] { "title^2", "content" } } },
                            filter = new { term = new { tenantId } } } } } },
                        new { knn = new { field = "embedding", query_vector = vector, k = 20, num_candidates = 200,
                                          filter = new { term = new { tenantId } } } }
                    },
                    rank_window_size = 50
                }
            },
            size = 8
        };

        // ⚠️ Typed-API retrievers в Elastic.Clients.Elasticsearch 9.x есть, но имена типов меняются между версиями;
        // низкоуровневый вызов через Transport устойчивее. Сверь сигнатуру RequestAsync для своей версии клиента.
        var resp = await es.Transport.RequestAsync<StringResponse>(
            Elastic.Transport.HttpMethod.POST, "/kb-chunks/_search",
            PostData.Serializable(body), cancellationToken: ct);

        return KbHit.ParseHits(resp.Body);
    }
}
```

Что важно в этом коде: **фильтр по tenant внутри kNN** (а не после — иначе top-k заполнится чужими документами и после фильтра останется 0), timeout и cancellation как в разделе 4, логирование времени каждого retriever'а для оценки (см. [[Evals и LLMOps — курс/05 — RAG-метрики|RAG-метрики]]).

### Elasticsearch vs pgvector vs OpenSearch для RAG

| Критерий | pgvector (Postgres) | Elasticsearch | OpenSearch |
|---|---|---|---|
| Когда уже есть | Основная БД — Postgres | Поиск по сайту/каталогу уже на ES | AWS-стек (Amazon OpenSearch Service / Serverless) |
| Гибрид BM25 + вектор | Полнотекст Postgres слабее BM25; гибрид — SQL + RRF вручную | Лучший в классе BM25 + retrievers (RRF/linear — ⚠️ лицензия) | BM25 + kNN, hybrid query + normalization processor, open source (Apache 2.0) |
| Масштаб векторов | До единиц-десятков млн на узле — нормально (HNSW, halfvec) | Сотни млн+, шардирование | Сотни млн+, шардирование |
| Транзакционность | ✅ Вектор и данные в одной транзакции — нет синхронизации | Производная проекция: outbox + reindex (раздел 5) | То же |
| Мультиарендность | RLS Postgres | Фильтры / индекс на тенанта / DLS (платно) | Фильтры, DLS в security plugin |
| Эксплуатация | Уже умеете | Отдельный кластер, лицензия | Отдельный кластер; на AWS — managed |
| Bedrock Knowledge Bases | Aurora PostgreSQL поддерживается | ⚠️ через партнёрские интеграции | OpenSearch Serverless — вариант по умолчанию |

Правило выбора: **начни с pgvector**, если данные уже в Postgres и объём умеренный; **Elasticsearch** — если поиск уже на нём или качество гибридного/лексического поиска критично (каталоги, документация с кодами); **OpenSearch** — AWS-first и Bedrock Knowledge Bases, или когда нужна полностью открытая лицензия.

### Лабораторное упражнение

1. Создай индекс `kb-chunks` (dense_vector 1024, `int8_hnsw`), загрузи 200+ чанков документации с embeddings из выбранной модели.
2. Сравни на 30 вопросах три режима: только BM25, только kNN, RRF. Посчитай recall@5 по ручной разметке.
3. Добавь `tenantId` и проверь разницу между фильтром внутри `knn` и post-filter.
4. Попробуй `semantic_text` на том же корпусе и сравни качество/латентность/стоимость.
5. Запиши ADR «Хранилище для RAG: ES vs pgvector vs OpenSearch» для своего проекта.

> [!warning] Типичные ошибки
> - Разная модель embeddings при индексации и запросе (или смена модели без переиндексации) — поиск «тихо» деградирует. Храни имя/версию модели в метаданных индекса.
> - `num_candidates` слишком мал — recall падает; слишком велик — латентность. Подбирай на golden set.
> - Сравнение «сырых» score BM25 и cosine — они несопоставимы; для этого и нужен RRF или нормализация.
> - Векторы занимают RAM: оцени `число векторов × dims × байт на измерение` (с квантованием — в 4–32 раза меньше) до выбора размера нод.

## Готовность после курса

Ты готов применить основы, если можешь объяснить mapping и analyzer, написать match/filter/aggregation запрос, подключить .NET клиент, спроектировать eventual consistency, обновить индекс через alias и описать как восстановить его из основной базы.

После раздела про vector/hybrid search: спроектировать индекс с `dense_vector`, написать гибридный запрос с RRF, объяснить лицензионные ограничения и обосновать выбор ES / pgvector / OpenSearch для RAG.

## Официальные материалы

- [Elasticsearch Search: set up](https://www.elastic.co/docs/solutions/search/set-up)
- [Быстрый старт: full-text и vector search](https://www.elastic.co/docs/solutions/search/get-started/quickstarts)
- [Elasticsearch: indexing and search concepts](https://www.elastic.co/docs/solutions/search)
- [REST API reference](https://www.elastic.co/docs/api/doc/elasticsearch/)
- [Retrievers](https://www.elastic.co/docs/reference/elasticsearch/rest-apis/retrievers) · [RRF retriever](https://www.elastic.co/docs/reference/elasticsearch/rest-apis/retrievers/rrf-retriever)
- [semantic_text GA](https://www.elastic.co/search-labs/blog/elasticsearch-semantic-text-ga)
