[[03 — Модели согласованности, CAP и PACELC|← Урок 3]] · [[00 — Оглавление|Оглавление]] · Следующий: [[05 — Partitioning и sharding]]

# Урок 4 — Replication

> [!summary] Коротко
> Репликация решает три разные задачи — **отказоустойчивость** (есть кому стать primary), **масштабирование чтения** и **близость к пользователю** (другой регион) — и у каждой своя цена. Leader/follower — стандарт для PostgreSQL/SQL Server; синхронная репликация бережёт данные ценой latency, асинхронная — быстрая, но при failover теряет хвост транзакций и даёт replication lag на чтениях. Multi-leader и leaderless (quorum) нужны редко и приносят конфликты записи. Главная прикладная задача — **read-your-writes** при чтении с реплик. ⏱️ ~2 ч.

## Цель

Уметь выбрать режим репликации под RPO/RTO и нагрузку, маршрутизировать чтения в .NET с учётом lag и объяснить, что происходит при failover.

## Термины

- **Leader (primary) / follower (replica, standby)** — узел, принимающий записи / узлы, применяющие его журнал.
- **Physical (streaming) replication** — PostgreSQL передаёт WAL побайтно; реплика — точная копия кластера, только чтение.
- **Logical replication** — передаются изменения строк (publication/subscription); можно выбирать таблицы, разные версии PG.
- **Sync / async** — коммит ждёт подтверждения реплики / не ждёт.
- **RPO / RTO** — сколько данных можно потерять / за сколько восстановиться.
- **Failover / switchover** — аварийное / плановое переключение primary.
- **Split brain** — два узла одновременно считают себя primary и принимают записи.
- **Fencing** — гарантированное отключение старого primary (STONITH, отзыв lease).
- **Quorum (W + R > N)** — в leaderless-системах запись на W узлов и чтение с R узлов пересекаются.
- **Replication slot** — объект PostgreSQL, удерживающий WAL, пока потребитель его не прочитал.

## Теория

### Три топологии

```mermaid
flowchart TB
    subgraph LF[Leader / Follower]
      P1[(Primary)] -->|WAL| R1[(Replica 1)]
      P1 -->|WAL| R2[(Replica 2)]
    end
    subgraph ML[Multi-leader]
      A[(Leader EU)] <-->|изменения + конфликты| B[(Leader US)]
    end
    subgraph LL[Leaderless, N=3]
      C[Клиент] -->|W=2| N1[(Node 1)] & N2[(Node 2)] & N3[(Node 3)]
    end
```

| Топология | Где встречается | Плюсы | Минусы |
|---|---|---|---|
| Leader/follower | PostgreSQL, SQL Server AG, Aurora, RDS, Azure Flexible Server | Простая модель, нет конфликтов записи | Записи масштабируются только вертикально; lag на репликах |
| Multi-leader | Гео-распределённые записи, offline-клиенты, Cosmos DB multi-region writes, pgEdge / BDR | Запись в ближайшем регионе | **Конфликты**: last-write-wins теряет данные, CRDT/merge — сложно |
| Leaderless (Dynamo-style) | Cassandra, ScyllaDB, DynamoDB внутри | Нет failover, доступность при отказе узлов | Tunable consistency, read repair, sloppy quorum; нет транзакций в привычном смысле |

### Sync vs async в PostgreSQL: `synchronous_commit`

| Значение | Коммит ждёт | Риск при падении primary |
|---|---|---|
| `off` | даже локальный flush WAL | потеря последних мс транзакций даже без failover |
| `local` | локальный flush | async-реплики могут не иметь хвоста |
| `remote_write` | реплика получила WAL в ОС | потеря при одновременном падении ОС реплики |
| `on` (с `synchronous_standby_names`) | реплика записала WAL на диск | нет потери, но чтение с реплики может ещё не видеть |
| `remote_apply` | реплика **применила** WAL | нет потери, и чтение с синхронной реплики видит запись |

`synchronous_standby_names = 'ANY 1 (r1, r2)'` — кворумный коммит: ждать любую одну из двух. Синхронная реплика без запасной = доступность записи зависит от двух узлов сразу. Уровень можно ставить **на транзакцию** (`SET LOCAL synchronous_commit = remote_apply`) — только для денег, а для логов — `local`.

### Failover и его цена

- **Async-репликация**: при failover теряется то, что не успело уйти (RPO = lag в момент аварии). Клиенту уже ответили 201, а заказа нет.
- **Split brain**: старый primary вернулся после сетевой проблемы и продолжает принимать записи. Решается fencing'ом и менеджером кластера (Patroni + etcd, pg_auto_failover) или managed-сервисом.
- **Managed**: Aurora / RDS Multi-AZ / Azure Flexible Server HA делают failover за вас; от приложения требуется: короткие таймауты подключения, retry на transient errors, DNS/endpoint, который переключается, и **отсутствие кэша IP** (см. урок про DNS в [[Resilient HTTP Communication в .NET — курс/00 — Оглавление|Resilient HTTP]]).

### Leaderless: кворумы

N=3, W=2, R=2 → W+R > N: множество узлов чтения пересекается с узлами записи, читатель увидит последнюю версию (по версии/таймстемпу). Но: конкурентные записи нужно разрешать (vector clocks / LWW), sloppy quorum при отказах нарушает гарантию, и «кворум» ≠ linearizability без дополнительных механизмов. Для .NET-разработчика это важно при работе с Cassandra/Scylla (`ConsistencyLevel.Quorum`) и при чтении документации DynamoDB/Cosmos.

### Replication lag и read-your-writes

Lag растёт от долгих запросов на реплике (конфликт с применением WAL: `max_standby_streaming_delay`), от пиков записи, от сетевых проблем. Три способа обеспечить read-your-writes (урок 3): читать с primary после записи; ждать, пока реплика догонит LSN; маршрутизировать на реплику только «чужие» и обзорные чтения.

## Практика

### Реплика в DataLab (docker-compose)

```bash
# init/01-replication.sh — выполняется на primary при первом старте
psql -v ON_ERROR_STOP=1 -U postgres <<'SQL'
CREATE ROLE replicator WITH REPLICATION LOGIN PASSWORD 'repl';
SQL
echo "host replication replicator all scram-sha-256" >> "$PGDATA/pg_hba.conf"
```

```yaml
  pg:
    # ... как в уроке 1
    volumes: ["pgdata:/var/lib/postgresql/data", "./init:/docker-entrypoint-initdb.d"]
  pg-replica:
    image: pgvector/pgvector:pg17
    depends_on: [pg]
    environment: { PGPASSWORD: repl }
    ports: ["5433:5432"]
    user: postgres
    entrypoint: >
      bash -c "until pg_isready -h pg; do sleep 1; done;
      rm -rf /var/lib/postgresql/data/*;
      pg_basebackup -h pg -U replicator -D /var/lib/postgresql/data -R -X stream -C -S replica1 &&
      chmod 700 /var/lib/postgresql/data && exec postgres"
```

> ⚠️ Compose не прогонялся; `-R` пишет `primary_conninfo` и `standby.signal`, `-C -S` создаёт слот. Если `rm -rf` упирается в права на volume — используй отдельный volume для реплики.

Мониторинг lag на primary:

```sql
SELECT application_name, state, sync_state, write_lag, flush_lag, replay_lag,
       pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn) AS bytes_behind
FROM pg_stat_replication;
```

### Маршрутизация чтений в .NET с consistency token

```csharp
// Npgsql multi-host: один DataSource, разные target session attributes
var multi = new NpgsqlDataSourceBuilder(
        "Host=localhost:5432,localhost:5433;Username=postgres;Password=secret;Database=datalab")
    .BuildMultiHost();
builder.Services.AddKeyedSingleton<NpgsqlDataSource>("primary",
    multi.WithTargetSession(TargetSessionAttributes.Primary));
builder.Services.AddKeyedSingleton<NpgsqlDataSource>("replica",
    multi.WithTargetSession(TargetSessionAttributes.PreferStandby));

public sealed class ReadRouter(
    [FromKeyedServices("primary")] NpgsqlDataSource primary,
    [FromKeyedServices("replica")] NpgsqlDataSource replica)
{
    public async Task<NpgsqlDataSource> ForRead(string? token, CancellationToken ct)
    {
        if (token is null) return replica;                       // обзорное чтение
        await using var cmd = replica.CreateCommand(
            "SELECT pg_is_in_recovery() AND pg_last_wal_replay_lsn() >= @lsn::pg_lsn");
        cmd.Parameters.AddWithValue("lsn", token);
        var caughtUp = (bool?)await cmd.ExecuteScalarAsync(ct) ?? false;
        return caughtUp ? replica : primary;                    // реплика отстаёт → primary
    }
}
```

> ⚠️ Если реплика недоступна, `PreferStandby` отдаст primary — тогда `pg_is_in_recovery()` = false и условие вернёт false, что корректно ведёт на primary. Для EF Core — два `DbContext` (`WriteDb`, `ReadDb` с `QueryTrackingBehavior.NoTracking`) на разных DataSource.

Транзакция, которой нужна гарантия «есть на реплике до ответа клиенту»:

```csharp
await db.Database.ExecuteSqlRawAsync("SET LOCAL synchronous_commit = remote_apply", ct); // внутри транзакции
```

## Грабли

> [!warning] Забытый replication slot
> Слот держит WAL, пока потребитель не прочитал. Отключённая реплика или CDC-коннектор (урок 7) со слотом = диск primary заполняется до падения. Мониторь `pg_replication_slots` и `max_slot_wal_keep_size`.

> [!warning] Аналитика на hot standby
> Долгий отчёт на реплике конфликтует с применением WAL: либо запрос отменяется (`canceling statement due to conflict with recovery`), либо реплика копит lag (`hot_standby_feedback = on` раздувает bloat на primary). Отчёты — в отдельный контур (урок 11).

> [!warning] Синхронная реплика одна
> `synchronous_standby_names = 'r1'` и r1 упал — все коммиты висят. Нужен `ANY 1 (r1, r2)` или автоматика, переводящая в async.

> [!warning] Пул соединений после failover
> Пулы держат соединения к старому primary; первые запросы падают. Нужны retry на transient-ошибки и короткие `Connection Lifetime`/`Timeout`.

## 💡 Архитектор-угол

Репликацию выбирают от **RPO/RTO и бюджета latency записи**, а не «чтобы было». Запиши в design doc: RPO (0 = нужна синхронная реплика), RTO (кто делает failover и как приложение переподключается), какие чтения идут на реплики и с какой гарантией, лимит lag и алерт. Multi-region с записью в обоих регионах почти всегда хуже, чем один регион записи + реплики для чтения + честный RPO — пока бизнес не готов платить за разрешение конфликтов.

## Самопроверка

> [!question]- Что теряется при failover с асинхронной репликацией?
> Транзакции, закоммиченные на primary, но не доставленные на реплику к моменту аварии. Клиент получил успех, а данных нет — RPO равен lag.

> [!question]- Чем `synchronous_commit = on` отличается от `remote_apply`?
> `on` ждёт записи WAL на диск синхронной реплики (нет потери), но запрос к реплике может ещё не видеть изменения. `remote_apply` ждёт применения — чтение с синхронной реплики видит запись.

> [!question]- Почему W + R > N даёт «свежее» чтение и чем оно не является?
> Множества узлов записи и чтения пересекаются, хотя бы один узел чтения имеет последнюю версию. Но это не linearizability: конкурентные записи, sloppy quorum и частичные записи требуют дополнительных механизмов.

> [!question]- Как реализовать read-your-writes при чтении с реплики?
> Вернуть клиенту LSN после записи; при чтении проверить `pg_last_wal_replay_lsn() >= lsn` на реплике, иначе читать с primary (или подождать с таймаутом).

> [!question]- Почему забытый replication slot опасен?
> Он не даёт удалять WAL; диск primary заполняется, и БД останавливается.

## Задание

- [ ] Добавить `pg-replica` в DataLab, проверить `pg_stat_replication`.
- [ ] Реализовать `ReadRouter` и эндпоинт `GET /orders/{id}` с учётом `X-Consistency-Token`.
- [ ] Эксперимент: нагрузить запись (k6 / `pgbench`), измерить `replay_lag`; запустить долгий запрос на реплике и увидеть конфликт recovery.
- [ ] Остановить реплику на 10 минут и наблюдать рост `pg_wal` и слота; записать порог для алерта.
- [ ] В `docs/data-design.md` раздел **4. Replication & HA**: RPO, RTO, топология, правила маршрутизации чтений.
