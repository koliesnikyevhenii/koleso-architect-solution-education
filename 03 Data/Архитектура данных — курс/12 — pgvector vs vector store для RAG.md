[[11 — OLTP vs OLAP и lakehouse|← Урок 11]] · [[00 — Оглавление|Оглавление]] · Следующий: [[13 — Практикум и итоговый тест]]

# Урок 12 — pgvector vs vector store для RAG

> [!summary] Коротко
> Векторный индекс для RAG — это ещё одна **производная копия** данных (урок 1), со своей stale window (урок 3), tenant-изоляцией (урок 9) и обязанностью стирать PII (урок 10). Поэтому главный вопрос не «какая vector DB быстрее», а «как индекс **остаётся свежим и правильным**». **pgvector** в существующем PostgreSQL даёт транзакции, JOIN с метаданными, RLS и CDC «бесплатно» и тянет миллионы–десятки миллионов векторов; **отдельный vector store** (OpenSearch, Qdrant, Pinecone, Azure AI Search) оправдан при очень больших объёмах, высоких QPS, нужных из коробки hybrid/rerank-функциях или managed-RAG (Bedrock Knowledge Bases). ⏱️ ~2 ч.

## Цель

Уметь выбрать между pgvector и выделенным хранилищем по измеримым критериям, настроить HNSW/IVFFlat, построить hybrid search в PostgreSQL и спроектировать конвейер свежести через CDC — с tenant-фильтром и стиранием.

## Термины

- **Embedding** — вектор фиксированной длины, отражающий смысл текста; создаётся моделью эмбеддингов.
- **Chunk** — фрагмент документа, который эмбеддится и возвращается в контекст LLM.
- **ANN (approximate nearest neighbor)** — приближённый поиск ближайших векторов; обменивает точность (recall) на скорость.
- **Recall@k** — доля истинных k ближайших соседей, найденных индексом.
- **HNSW** — многоуровневый граф близости: высокий recall и скорость, дорогое построение и память. Параметры: `m`, `ef_construction`, `hnsw.ef_search`.
- **IVFFlat** — векторы разбиты на `lists` кластеров, поиск по `probes` ближайшим; быстрее строится, меньше памяти, требует данных при построении.
- **Distance**: cosine (`<=>`), L2 (`<->`), inner product (`<#>`) в pgvector.
- **Pre-/post-filtering** — фильтр по метаданным до или после ANN; post-filter может вернуть меньше k результатов.
- **Iterative index scan** — pgvector продолжает обход индекса, пока не наберёт k строк, прошедших фильтр.
- **Hybrid search** — сочетание лексического (BM25/full-text) и векторного поиска; слияние, например, через **RRF** (Reciprocal Rank Fusion).

## Теория

### Место векторного индекса в архитектуре

```mermaid
flowchart LR
    SRC[(SoT: products,<br/>articles, tickets)] -->|CDC / outbox, урок 7| K[(Kafka)]
    K --> IDX[Embedding indexer<br/>chunk → embed → upsert]
    IDX --> EMB(Embedding model<br/>Bedrock / Voyage / local)
    IDX --> V[(document_chunks<br/>pgvector + tsvector + RLS)]
    Q[Вопрос пользователя] --> RET[Retriever:<br/>tenant filter + hybrid + rerank]
    RET --> V
    RET --> LLM[Claude:<br/>ответ с цитатами]
    ER[CustomerErased / delete] -.-> IDX
```

### pgvector — что важно знать (проверено 2026-12-18)

- Версия **1.0.0** (2026-12-08): iterative index scans для HNSW **включены по умолчанию**, для IVFFlat `probes` по умолчанию = `sqrt(lists)`, асинхронный I/O для индексов, поддержка PostgreSQL 13 и 14 прекращена. До 1.0 iterative scans нужно было включать вручную (`SET hnsw.iterative_scan = relaxed_order`). ⚠️ Какой режим (`strict_order`/`relaxed_order`) стал дефолтом — сверь с README.
- Типы: `vector` (индексируется до 2000 измерений), `halfvec` (2 байта на значение, индексируется до 4000), `sparsevec`, `bit` (binary quantization).
- Managed: доступен в Aurora/RDS PostgreSQL и Azure Database for PostgreSQL Flexible Server (версии расширения у провайдеров отстают — проверь).

### HNSW vs IVFFlat

| | HNSW | IVFFlat |
|---|---|---|
| Recall/скорость | Лучше при той же latency | Хуже, зависит от `probes` |
| Построение | Медленное, много памяти (`maintenance_work_mem`) | Быстрое, но нужны данные заранее (кластеры по существующим строкам) |
| Вставки после построения | Нормально | Кластеры «стареют» → периодический `REINDEX` |
| Параметры | `m` (16), `ef_construction` (64), `hnsw.ef_search` (40) на запрос | `lists` (≈ rows/1000 до 1M строк), `probes` |
| Когда | По умолчанию | Очень большие объёмы с ограниченной памятью, пакетные загрузки |

### Оценка ресурсов (back-of-envelope)

1 млн чанков × 1024 измерения × 4 байта ≈ **4 ГБ** только векторов, плюс граф HNSW и TOAST; `halfvec` — вдвое меньше. Индекс должен помещаться в память, иначе latency растёт на порядок. Отсюда практическая граница pgvector на одной машине — **единицы–десятки миллионов** чанков; дальше — партиционирование по tenant (урок 5), Citus или выделенный store.

### Критерии выбора

| Критерий | pgvector в своём PostgreSQL | Выделенный vector store / managed RAG |
|---|---|---|
| Свежесть и согласованность | Чанки в той же БД, можно обновлять в транзакции или через CDC | Всегда асинхронная синхронизация |
| Фильтры по метаданным, JOIN, RLS | Полный SQL + RLS (урок 9) | Фильтры есть, RLS-эквивалент — своими силами (namespace/collection на tenant) |
| Hybrid search | `tsvector` + вектор + RRF вручную | Часто встроено (OpenSearch, Azure AI Search, Weaviate, Qdrant) |
| Масштаб | До ~десятков млн при достаточной RAM | Сотни млн–миллиарды, шардирование встроено |
| Операционка | Уже есть (бэкапы, мониторинг) | Ещё одна система, ещё одно место для PII |
| Стоимость | Входит в БД (но RAM/CPU делится с OLTP) | Отдельный счёт; managed удобнее |
| Экосистема AWS | Aurora PostgreSQL + pgvector — бэкенд Bedrock Knowledge Bases | OpenSearch Serverless, S3 Vectors ⚠️ |

Правило по умолчанию для .NET-команды: **pgvector, пока не доказано обратное** (метрики recall, latency, объём), — но в **отдельной БД/кластере** от OLTP, если нагрузка поиска заметная.

### Свежесть через CDC

- Изменение документа/товара → событие (урок 7) → indexer: перечанковать, пересчитать эмбеддинги только изменённых чанков (hash контента), upsert с `source_version`.
- Удаление/стирание → удалить чанки по `source_id` (урок 10).
- Смена модели эмбеддингов = **полная переиндексация**: колонка `embedding_model`, новая таблица/колонка, переключение retriever'а флагом — тот же blue/green, что для проекций (урок 8).
- Метрики: lag индекса, доля чанков устаревшей версии, стоимость эмбеддингов.

## Практика

### Схема и индексы

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE document_chunks (
    tenant_id uuid NOT NULL,
    id uuid NOT NULL,
    source_type text NOT NULL,            -- product | article
    source_id uuid NOT NULL,
    source_version bigint NOT NULL,
    chunk_no int NOT NULL,
    content text NOT NULL,
    content_hash bytea NOT NULL,
    embedding_model text NOT NULL,
    embedding vector(1024) NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED,
    PRIMARY KEY (tenant_id, id)
);
CREATE INDEX ON document_chunks USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
CREATE INDEX ON document_chunks USING gin (tsv);
CREATE INDEX ON document_chunks (tenant_id, source_id);
ALTER TABLE document_chunks ENABLE ROW LEVEL SECURITY;   -- политика как в уроке 9
```

### EF Core + Microsoft.Extensions.AI

```csharp
// NuGet: Pgvector.EntityFrameworkCore (⚠️ версию под Npgsql 10 проверь на nuget.org)
builder.Services.AddDbContext<DataLabDb>(o => o.UseNpgsql(cs, npg => npg.UseVector()));

public sealed class DocumentChunk
{
    public Guid TenantId { get; set; }
    public Guid Id { get; set; }
    public Guid SourceId { get; set; }
    public long SourceVersion { get; set; }
    public string Content { get; set; } = "";
    public string EmbeddingModel { get; set; } = "";
    [Column(TypeName = "vector(1024)")] public Vector Embedding { get; set; } = null!;
}

public sealed class Retriever(DataLabDb db, IEmbeddingGenerator<string, Embedding<float>> embed)
{
    public async Task<IReadOnlyList<DocumentChunk>> SearchAsync(string question, int k, CancellationToken ct)
    {
        var q = new Vector((await embed.GenerateAsync([question], cancellationToken: ct))[0].Vector);
        return await db.Chunks                                 // tenant filter — глобальный (урок 9) + RLS
            .OrderBy(c => c.Embedding.CosineDistance(q))
            .Take(k)
            .ToListAsync(ct);
    }
}
```

`IEmbeddingGenerator` — абстракция `Microsoft.Extensions.AI`; реализацию подключи под провайдера (Amazon Bedrock — Titan/Cohere embeddings, Voyage AI, локальная модель через Ollama). У Anthropic нет собственной модели эмбеддингов. ⚠️ Имена моделей и пакетов-адаптеров проверь в момент реализации.

### Hybrid search с RRF в одном SQL

```sql
WITH vec AS (
    SELECT id, row_number() OVER (ORDER BY embedding <=> @q) AS r
    FROM document_chunks ORDER BY embedding <=> @q LIMIT 40
), lex AS (
    SELECT id, row_number() OVER (ORDER BY ts_rank_cd(tsv, plainto_tsquery('simple', @text)) DESC) AS r
    FROM document_chunks WHERE tsv @@ plainto_tsquery('simple', @text) LIMIT 40
)
SELECT c.id, c.content,
       coalesce(1.0 / (60 + vec.r), 0) + coalesce(1.0 / (60 + lex.r), 0) AS score
FROM document_chunks c
LEFT JOIN vec ON vec.id = c.id LEFT JOIN lex ON lex.id = c.id
WHERE vec.id IS NOT NULL OR lex.id IS NOT NULL
ORDER BY score DESC LIMIT 8;
```

Лексическая часть ловит артикулы, SKU и редкие имена, которые эмбеддинги «размывают».

### Измерить recall

```sql
-- точный ответ (без индекса) vs ANN — на 100 тестовых вопросах
BEGIN; SET LOCAL enable_indexscan = off; SELECT id FROM document_chunks ORDER BY embedding <=> @q LIMIT 10; COMMIT;
SET hnsw.ef_search = 100;  -- выше recall, выше latency
```

Набор вопросов и метрики — материал для [[Evals и LLMOps — курс/00 — Оглавление|Evals и LLMOps — курс]] (golden set для retrieval).

## Грабли

> [!warning] Фильтр после ANN без iterative scan
> Индекс вернул 40 ближайших, после фильтра по tenant осталось 2. На pgvector < 1.0 — включай iterative scans или партиционируй по tenant; на 1.0 проверь, что они активны.

> [!warning] Нет tenant-изоляции в векторном индексе
> Ассистент цитирует документ другого клиента. Tenant-фильтр + RLS на `document_chunks`, тест изоляции, как в уроке 9.

> [!warning] Смешанные модели эмбеддингов в одном индексе
> Векторы разных моделей несравнимы — поиск молча деградирует. Колонка `embedding_model` и полная переиндексация при смене.

> [!warning] Векторный поиск в той же БД, что и OLTP, без лимитов
> Построение HNSW и тяжёлые запросы съедают RAM/CPU у транзакций. Отдельный инстанс или реплика для retrieval при заметной нагрузке.

> [!warning] «Векторный индекс — это не PII»
> Чанки содержат исходный текст, а эмбеддинг может частично восстанавливаться. Стирание должно доходить и сюда (урок 10).

## 💡 Архитектор-угол

Для RAG-решения в design doc: источник → чанкинг → модель эмбеддингов (и стратегия смены) → хранилище → свежесть (lag SLO) → изоляция tenants → стирание → метрики качества (recall@k, faithfulness) → стоимость. Это прямой мост к [[AI Education Plan]] (Этап 2 — RAG) и к [[Трек — Amazon Bedrock (.NET Solution Architect)]] (Knowledge Bases с бэкендом Aurora pgvector или OpenSearch). Позиция архитектора на пресейле: «начинаем с pgvector в managed PostgreSQL, измеряем recall и latency на ваших данных, переходим на выделенный store, только если цифры этого требуют» — это и дешевле, и честнее, чем начинать с модной vector DB.

## Самопроверка

> [!question]- Почему векторный индекс — это «ещё одна производная копия» и что из этого следует?
> Он строится из SoT и отстаёт от него. Значит, нужны механизм синхронизации (CDC), SLO на lag, rebuild, tenant-изоляция и стирание PII — те же правила, что для проекций и кэша.

> [!question]- Когда HNSW, а когда IVFFlat?
> HNSW по умолчанию: лучший recall/latency, нормально переносит вставки. IVFFlat — при ограниченной памяти и пакетной загрузке, с периодическим перестроением.

> [!question]- В чём проблема post-filtering и как её решает pgvector?
> ANN возвращает k ближайших, фильтр отбрасывает часть — результатов меньше k. Iterative index scans продолжают обход, пока не наберут k прошедших фильтр (в 1.0 включены для HNSW по умолчанию); альтернатива — партиционирование по фильтру.

> [!question]- Зачем hybrid search, если есть эмбеддинги?
> Эмбеддинги плохо ловят точные токены: артикулы, коды ошибок, имена. Лексический поиск дополняет их; RRF объединяет ранжирования без калибровки скоров.

> [!question]- Назови три измеримых причины уйти с pgvector на выделенный store.
> Объём векторов, не помещающийся в RAM одного узла; QPS/latency, недостижимые без шардирования; требования к встроенным функциям (multi-tenant namespaces на большом масштабе, managed hybrid + rerank) или managed-RAG провайдера.

## Задание

- [ ] Создать `document_chunks` с HNSW + GIN + RLS в DataLab.
- [ ] В `DataLab.Projector` написать indexer: CDC `products` → чанки описаний → эмбеддинги → upsert по `content_hash`; удаление по `CustomerErased`/delete.
- [ ] Эндпоинт `POST /ask`: hybrid retrieval → Claude с цитатами чанков.
- [ ] Измерить recall@10 и p95 latency при `ef_search` 40 / 100 / 200 на 100 вопросах; записать таблицу.
- [ ] Изменить описание товара и замерить время до появления в результатах поиска (lag индекса).
- [ ] В `docs/data-design.md` раздел **12. Vector search / RAG**: выбор хранилища с цифрами, свежесть, изоляция, стирание, смена модели.
