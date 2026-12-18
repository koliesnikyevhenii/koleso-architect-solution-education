[[01 — Роль архитектора|← Урок 1]] · [[00 — Оглавление|Оглавление]] · Следующий: [[03 — Back-of-envelope оценки]]

# Урок 2 — Quality attributes и сценарии

> [!summary] Коротко
> Функциональные требования говорят, **что** система делает; архитектуру определяют **quality attributes** — **насколько хорошо** она это делает (быстро, надёжно, безопасно, дёшево, легко менять). «Должно быть быстро» — не требование. Требование — **QA-сценарий**: кто/что воздействует, на что, в каких условиях, какая реакция и **как измерить**. Сценарии сортируются в **utility tree** по важности и сложности — и это главный вход для всех последующих решений.

## Цель

Знать модель ISO/IEC 25010:2023, писать QA-сценарии по шести частям, строить utility tree и находить architecturally significant requirements для своей системы.

## Термины

- **Quality attribute (QA)** — измеримое свойство системы: performance efficiency, reliability (availability), security, maintainability (modifiability), compatibility, flexibility (scalability), interaction capability, safety, functional suitability.
- **NFR (non-functional requirement)** — бытовое название того же; архитекторы предпочитают «quality requirement», потому что «non-functional» звучит как «неважное».
- **QA scenario** — шесть частей: **source → stimulus → artifact → environment → response → response measure**.
- **Utility tree** — дерево: Utility → QA → уточнение → сценарии с оценкой **(H/M/L важность, H/M/L сложность)**.
- **ASR** — сценарии с оценкой (H, H) или (H, M): именно они двигают архитектуру.
- **SLI / SLO / SLA** — метрика / целевое значение / договорное обязательство с последствиями.

## Теория

### ISO/IEC 25010:2023 — словарь качеств

В редакции 2023 года модель качества продукта — **9 характеристик**: functional suitability, performance efficiency, compatibility, **interaction capability** (бывшая usability), reliability, security, maintainability, **flexibility** (бывшая portability; добавлена подхарактеристика **scalability**), и новая — **safety**.

| Характеристика | Ключевые подхарактеристики | Вопрос для Umbraco-сайта |
|---|---|---|
| Performance efficiency | time behaviour, resource utilization, capacity | p95 страницы при ×10 трафика? |
| Reliability | availability, fault tolerance, recoverability | Что, если Azure SQL недоступен 5 минут? |
| Security | confidentiality, integrity, authenticity, accountability | Кто может опубликовать контент? Аудит? |
| Maintainability | modularity, reusability, analysability, modifiability, testability | Сколько стоит новый тип блока? |
| Flexibility | adaptability, scalability, installability, replaceability | Можно ли сменить CRM без переписывания? |
| Compatibility | co-existence, interoperability | Как живём рядом с ERP клиента? |
| Interaction capability | learnability, user error protection, inclusivity | Редактор соберёт лендинг без разработчика? |
| Safety | fail safe, hazard warning | Обычно не актуально для сайтов; актуально для робототехники |

> Не нужно цитировать стандарт клиенту — он нужен как **чек-лист**, чтобы не забыть качество, о котором никто не сказал (чаще всего: recoverability, accountability, replaceability).

### Шесть частей QA-сценария

```mermaid
flowchart LR
    S[Source<br/>кто/что] --> ST[Stimulus<br/>событие]
    ST --> A[Artifact<br/>на что действует]
    E[Environment<br/>в каких условиях] -.-> A
    A --> R[Response<br/>что делает система]
    R --> M[Response measure<br/>как измеряем]
```

Пример — плохо: «Сайт должен быть быстрым».
Хорошо:

| Часть | Значение |
|---|---|
| Source | Анонимный посетитель из Израиля |
| Stimulus | Открывает страницу кампании |
| Artifact | Публичный сайт (Umbraco + CDN) |
| Environment | Пик TV-кампании: 10× обычного трафика (≈ 300 RPS), кэш прогрет |
| Response | Страница отдана полностью |
| Response measure | p95 TTFB ≤ 300 мс, ошибок ≤ 0.1% за 15-минутное окно |

Ещё примеры сценариев для типичной агентской системы:

- **Availability:** Azure SQL primary недоступна (stimulus) в рабочее время → публичный сайт продолжает отдавать опубликованный контент из кэша/CDN, backoffice показывает баннер «только чтение»; **публичный сайт — 0 ошибок 5xx**, восстановление записи ≤ 15 мин после failover.
- **Modifiability:** маркетинг просит новый блок «Отзывы» → разработчик добавляет document type + view + тест; **≤ 1 дня работы, без изменений в других блоках**.
- **Security:** редактор с ролью «Writer» пытается опубликовать страницу → публикация запрещена, событие в аудит-логе; **100% попыток логируются, 0 обходов в пентесте**.
- **Deployability:** релиз в прод → blue/green через deployment slots; **≤ 10 мин, 0 даунтайма, откат ≤ 2 мин**.
- **Cost:** трафик растёт ×3 → стоимость хостинга растёт **не более ×1.5** (за счёт CDN и кэша).

### Utility tree

```mermaid
flowchart TD
    U[Utility] --> P[Performance]
    U --> AV[Availability]
    U --> MO[Modifiability]
    U --> SE[Security]
    U --> CO[Cost]
    P --> P1["(H,M) p95 ≤ 300 мс при 300 RPS"]
    AV --> A1["(H,H) SQL недоступен — сайт читает из кэша"]
    AV --> A2["(M,L) Релиз без даунтайма"]
    MO --> M1["(H,L) Новый блок ≤ 1 дня"]
    MO --> M2["(M,H) Замена CRM без переписывания форм"]
    SE --> S1["(H,M) Роли редакторов + аудит"]
    CO --> C1["(M,M) Рост трафика ×3 → счёт ≤ ×1.5"]
```

Первая буква — **важность для бизнеса**, вторая — **сложность/риск реализации**. (H,H) и (H,M) — твои ASR. (H,L) — важно, но просто: сделать и не обсуждать. (L,H) — подозрение на gold-plating.

### Откуда брать сценарии

1. **Бизнес-цели** из урока 1: каждая цель → 1–3 сценария.
2. **Инциденты** прошлого года: каждый серьёзный инцидент = нарушенный сценарий, который никто не записал.
3. **Quality Attribute Workshop (QAW)** — 2-часовая встреча со стейкхолдерами: каждый пишет сценарии на стикерах, потом голосование. Работает и в формате Miro.
4. **Чек-лист ISO 25010** — для забытых характеристик.

## Практика

QA-сценарий становится **SLO** и проверяется метрикой. Пример: сценарий p95 ≤ 300 мс → метрика ASP.NET Core `http.server.request.duration` → алерт.

```csharp
// Program.cs — OpenTelemetry метрики для измерения сценария производительности
builder.Services.AddOpenTelemetry()
    .ConfigureResource(r => r.AddService("client-site"))
    .WithMetrics(m => m
        .AddAspNetCoreInstrumentation()   // http.server.request.duration (histogram, секунды)
        .AddHttpClientInstrumentation()   // исходящие вызовы к CRM / API
        .AddRuntimeInstrumentation()
        .AddAzureMonitorMetricExporter()); // ⚠️ пакет Azure.Monitor.OpenTelemetry.Exporter; либо UseAzureMonitor() из Azure.Monitor.OpenTelemetry.AspNetCore

// Явная метка «тип страницы», чтобы сценарий мерить по страницам кампаний, а не по всему сайту
app.Use(async (ctx, next) =>
{
    await next();
    var tagsFeature = ctx.Features.Get<IHttpMetricsTagsFeature>(); // .NET 8+
    tagsFeature?.Tags.Add(new("page.kind", ctx.Request.Path.StartsWithSegments("/campaign") ? "campaign" : "other"));
});
```

KQL для проверки сценария в Application Insights (⚠️ имена таблиц/колонок зависят от режима экспорта — `requests` для классического SDK, `AppRequests` для workspace-based):

```kusto
AppRequests
| where TimeGenerated > ago(1d) and Url has "/campaign"
| summarize p95 = percentile(DurationMs, 95), errors = countif(Success == false) * 100.0 / count()
    by bin(TimeGenerated, 15m)
| where p95 > 300 or errors > 0.1
```

## Грабли

> [!warning] Сценарий без меры
> «Система должна выдерживать нагрузку» нельзя ни проверить, ни провалить. Нет response measure — нет требования, есть пожелание.

> [!warning] Средние вместо перцентилей
> «Среднее время 200 мс» скрывает 5% пользователей с 4-секундными страницами. Для latency — p95/p99; для availability — окно и бюджет ошибок.

> [!warning] Все качества = High
> Если всё приоритет — ничего не приоритет. Заставь стейкхолдеров выбрать: «Что важнее — релизить каждый день или 99.95%?» Ответ формирует архитектуру.

> [!warning] Забытые «скучные» качества
> Recoverability (а backup восстанавливали?), accountability (кто удалил страницу?), replaceability (vendor lock-in) обычно всплывают только после инцидента.

## 💡 Архитектор-угол

Utility tree — лучший инструмент **переговоров** с клиентом. Когда клиент хочет «99.99% и бюджет как у визитки», ты показываешь дерево и цену каждого (H,H)-сценария: «99.99% = multi-region + Front Door + geo-replicated SQL ≈ ×2.5 к счёту. 99.9% — текущая архитектура». Решение остаётся за клиентом, но теперь оно **осознанное и записанное**.

## Самопроверка

> [!question]- Назови шесть частей QA-сценария.
> Source, stimulus, artifact, environment, response, response measure. Без environment сценарий двусмыслен (обычный трафик или пик?), без measure — непроверяем.

> [!question]- Что изменилось в ISO/IEC 25010:2023 по сравнению с 2011?
> 9 характеристик вместо 8: добавлена Safety; Usability переименована в Interaction capability, Portability — в Flexibility (с новой подхарактеристикой Scalability).

> [!question]- Как по utility tree найти ASR?
> Сценарии с высокой важностью и высокой/средней сложностью (H,H), (H,M). Они определяют ключевые архитектурные решения; (H,L) просто реализуют, (L,H) — кандидаты на отказ.

> [!question]- Почему для latency используют p95/p99, а не среднее?
> Распределение латентности с длинным хвостом; среднее скрывает медленных пользователей, а в цепочке вызовов хвосты складываются — p99 зависимости становится типичным для вызывающего.

> [!question]- Откуда брать сценарии, если клиент ничего не формулирует?
> Из бизнес-целей, прошлых инцидентов, Quality Attribute Workshop со стейкхолдерами и чек-листа ISO 25010; гипотезы помечать «подтвердить» и согласовывать.

## Задание

- [ ] Создать `docs/architecture/quality-scenarios.md`: 8–12 сценариев в формате таблицы из 6 частей, минимум по performance, availability, modifiability, security, cost, deployability.
- [ ] Построить utility tree (mermaid) с оценками (H/M/L, H/M/L) и выделить 3–5 ASR.
- [ ] Для двух сценариев найти **текущее** значение метрики в Application Insights (или честно записать «не измеряется» — это тоже находка).
- [ ] Отметить один сценарий, который, по твоему мнению, уже нарушается в проде.
