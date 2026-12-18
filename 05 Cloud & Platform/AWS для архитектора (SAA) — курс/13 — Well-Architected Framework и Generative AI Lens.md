[[12 — Стоимость и FinOps|← Урок 12]] · [[00 — Оглавление|Оглавление]] · Следующий: [[14 — Landing zone и multi-account]]

# Урок 13 — Well-Architected Framework и Generative AI Lens

> [!summary] Коротко
> **AWS Well-Architected Framework (WAF)** — шесть столпов (Operational Excellence, Security, Reliability, Performance Efficiency, Cost Optimization, Sustainability), набор вопросов и best practices, по которым проводят **Well-Architected Review**: находишь high/medium risk issues (HRI/MRI), приоритизируешь, составляешь план улучшений, повторяешь через milestones. **Lenses** расширяют фреймворк для конкретных нагрузок: Serverless, SaaS, Container Build ⚠️, **Machine Learning**, **Generative AI Lens** (обновлён в ноябре 2025 вместе с новым **Responsible AI Lens**). Весь экзамен SAA по сути построен на этих столпах; а GenAI Lens — мост от «AWS-архитектора» к «AI-архитектору».

**SAA-домены:** все (фреймворк — основа формулировок экзамена). **⏱️ 3 ч**

## Цель

- Знать столпы и их ключевые принципы так, чтобы узнавать их в любом вопросе.
- Провести Well-Architected Review собственной системы (OrderFlow) в AWS Well-Architected Tool.
- Понимать структуру Generative AI Lens и применять её к AI-функции поверх Bedrock.
- Встроить review в процесс команды, а не делать «раз для галочки».

## Термины

- **Pillar** — столп: область качества.
- **Design principles** — принципы столпа (например, Reliability: «automatically recover from failure», «test recovery procedures», «scale horizontally», «stop guessing capacity», «manage change through automation»).
- **Best practice / question** — конкретные вопросы (`REL 9: How do you back up data?`) с перечнем практик.
- **HRI / MRI** — high / medium risk issue.
- **Workload** — набор компонентов, дающих бизнес-ценность (единица ревью).
- **Milestone** — снимок состояния ревью для отслеживания прогресса.
- **Lens / custom lens** — расширение набора вопросов (официальное или своё, в JSON).
- **Well-Architected Tool** — бесплатный сервис в консоли для проведения ревью.

## Теория

### Шесть столпов на одной странице

| Столп | Ключевой вопрос | Типичные практики (и уроки курса) |
|---|---|---|
| **Operational Excellence** | Как мы работаем, меняем и учимся? | IaC (15), наблюдаемость (09), runbooks, малые частые изменения, post-incident reviews |
| **Security** | Как защищены данные, системы, люди? | Сильная идентичность и least privilege (02), трассируемость (09/10), защита на всех уровнях (03), шифрование (10), готовность к инцидентам |
| **Reliability** | Как система переносит отказы и меняется? | Multi-AZ, автоматическое восстановление, квоты, DR и тесты восстановления (11), слабая связанность (07) |
| **Performance Efficiency** | Используем ли ресурсы эффективно при росте? | Правильный тип compute/БД (04, 06), кэш, CDN, serverless, эксперименты |
| **Cost Optimization** | Платим ли за ценность? | Модель покупки, видимость, правильный размер, управляемые сервисы (12) |
| **Sustainability** | Минимизируем ли влияние на окружающую среду? | Утилизация, Graviton, managed/serverless, жизненный цикл данных (05) |

Компромиссы между столпами — суть архитектуры: Warm Standby повышает Reliability и снижает Cost; SSE-KMS повышает Security и стоит денег/латентности. Хороший ревью **фиксирует осознанные компромиссы**, а не стремится к нулю рисков.

### Процесс ревью

```mermaid
flowchart LR
    P[Подготовка:<br/>границы workload,<br/>участники, артефакты] --> R[Ревью по вопросам<br/>столпов + lenses]
    R --> I[Список HRI/MRI]
    I --> PR[Приоритизация по<br/>риску и цене исправления]
    PR --> IP[Improvement plan<br/>в бэклоге]
    IP --> M[Milestone]
    M -. каждые 3–6 мес<br/>или после крупных изменений .-> R
```

Практические правила:
- Ревью — **разговор, а не аудит**: «как вы делаете X?», без обвинений. Участники — tech lead, ops/SRE, security, продукт.
- 2–4 часа на workload. Ответы — с доказательствами (ссылки на дашборды, Terraform, runbook).
- Не пытайся закрыть все HRI сразу: 3–5 главных улучшений на квартал.
- Well-Architected Tool умеет **review templates** и **profiles** (бизнес-приоритеты, влияющие на порядок вопросов), интеграцию с Trusted Advisor ⚠️ и Jira ⚠️.

### Generative AI Lens

Лента описывает best practices для нагрузок на foundation models по **шести столпам** и по **фазам жизненного цикла GenAI** (scoping → выбор модели → кастомизация → разработка и интеграция → развёртывание → непрерывное улучшение ⚠️ — сверь названия фаз в документе). Ревизия ноября 2025 добавила разделы про agentic workflows, data architecture и расширила responsible AI-преамбулу.

Ключевые вопросы ленты в переводе на практику:

| Столп | Что проверить в AI-функции |
|---|---|
| Operational Excellence | Есть ли **evals** (офлайн-набор + онлайн-метрики качества), версионирование промптов, трассировка цепочек (вход/выход, tool calls), human feedback loop? |
| Security | Prompt injection (прямой и через RAG-документы), Guardrails, least privilege для tools/агентов, PII в промптах и логах, изоляция данных тенантов в RAG |
| Reliability | Квоты/throttling модели, fallback на другую модель/регион (cross-region inference), таймауты стриминга, идемпотентность tool calls |
| Performance | Выбор модели по задаче (маленькая для классификации, большая для рассуждений), prompt caching, стриминг, латентность RAG |
| Cost | Стоимость на запрос, routing по сложности, batch inference, кэширование, лимиты на тенанта |
| Sustainability | Минимально достаточная модель, отсутствие лишних вызовов, повторное использование эмбеддингов |

Отдельно **Responsible AI Lens** — справедливость, объяснимость, контроль, приватность, безопасность, управление ⚠️ (перечень измерений сверь в документе). Для израильского рынка и ЕС (AI Act) это всё чаще часть требований заказчика.

## Практика

Шаблон документа ревью (в репозитории, рядом с ADR) — `docs/well-architected/2027-Q1.md`:

```markdown
# Well-Architected Review — OrderFlow — 2027-Q1
Workload: OrderFlow (OrderApi, InvoiceWorker, Aurora, SQS, EventBridge), prod, eu-central-1
Участники: … · Lenses: Serverless, Generative AI (для фичи «AI-ответы на вопросы о заказе»)

## Итог
| Столп | HRI | MRI | Комментарий |
|---|---|---|---|
| Security | 1 | 2 | Нет ротации ключа партнёра |
| Reliability | 2 | 1 | DR не тестировался; нет квот в DR-регионе |

## Улучшения (приоритет)
1. REL — квартальный restore test (владелец, срок, критерий готовности)
2. SEC — Secrets Manager rotation для payment-provider-key
3. COST — Compute SP на 60 % базы Fargate

## Осознанные риски (accepted)
- Single region для prod: RTO 8 ч приемлем по договорённости с бизнесом (ссылка на ADR-0007)
```

Workload в Well-Architected Tool через CLI (чтобы ревью жили как код):

```bash
aws wellarchitected create-workload --workload-name orderflow-prod \
  --description "OrderFlow production" --environment PRODUCTION \
  --aws-regions eu-central-1 --review-owner "team-orders" \
  --lenses wellarchitected serverless genai --profile lab   # ⚠️ точные alias lenses проверь: aws wellarchitected list-lenses
aws wellarchitected create-milestone --workload-id <id> --milestone-name 2027-Q1 --profile lab
```

Минимальная «Guardrails + трассировка» AI-функции в стиле GenAI Lens (подробно — Bedrock-трек):

```csharp
// Microsoft.Extensions.AI поверх Bedrock: телеметрия цепочки и ограничение tool calls
IChatClient chat = new ChatClientBuilder(bedrockChatClient)   // ⚠️ создание клиента — см. Bedrock-трек, Модуль 1
    .UseOpenTelemetry(sourceName: "OrderFlow.AI", configure: c => c.EnableSensitiveData = false)
    .UseFunctionInvocation(configure: f => f.MaximumIterationsPerRequest = 3)
    .Build();

var response = await chat.GetResponseAsync(
    [new(ChatRole.System, "Отвечай только о заказах текущего пользователя."), new(ChatRole.User, question)],
    new ChatOptions { MaxOutputTokens = 500, Tools = [AIFunctionFactory.Create(GetOrderStatus)] }, ct);
```

## Грабли

> [!warning] Ревью как экзамен
> Если команда боится ревью, она «приукрашивает» ответы — и HRI не находятся. Подавай как помощь, результаты — команде, а не руководству в виде рейтинга.

> [!warning] Список рисков без владельцев
> HRI без владельца и срока в бэклоге = ничего не изменится до следующего ревью.

> [!warning] Lens, применённый механически
> GenAI Lens для фичи, которая делает один вызов модели в месяц, даст 80 нерелевантных вопросов. Ставь «Not applicable» с причиной.

> [!warning] Только технические столпы
> Sustainability и Cost часто пропускают как «неважные». На экзамене и у крупных заказчиков (ESG-отчётность) — важны.

## 💡 Архитектор-угол

Well-Architected — лучший инструмент перехода тимлид → архитектор: он даёт **общий язык** с CTO заказчика и AWS-аккаунт-менеджером. Предложи агентству регулярный сервис «Well-Architected Review проекта» — для партнёров AWS это ещё и программа с финансированием исправлений ⚠️ (Well-Architected Partner Program — проверь условия). Для AI-направления: собственная **custom lens** агентства (вопросы про Umbraco + AI-функции, evals, prompt injection через контент CMS) — отличный артефакт для портфолио AI-архитектора и связка с [[AI Education Plan]].

## Самопроверка

> [!question]- Назови шесть столпов Well-Architected.
> Operational Excellence, Security, Reliability, Performance Efficiency, Cost Optimization, Sustainability.

> [!question]- К какому столпу относится «тестировать процедуры восстановления»? А «использовать управляемые сервисы, чтобы сократить операционную нагрузку»?
> Первое — Reliability. Второе встречается в нескольких: Operational Excellence и Cost/Sustainability; на экзамене контекст вопроса подскажет.

> [!question]- Что делать с HRI, который бизнес сознательно не хочет закрывать?
> Зафиксировать как accepted risk с обоснованием (ADR), владельцем и датой пересмотра.

> [!question]- Какие специфические для GenAI риски безопасности проверяет Generative AI Lens?
> Prompt injection (в т.ч. через RAG-контент), утечка чувствительных данных в промптах/ответах/логах, избыточные права инструментов агентов, отсутствие guardrails, изоляция данных тенантов.

> [!question]- Как часто проводить ревью?
> При проектировании, перед go-live, затем каждые 3–6 месяцев и после крупных изменений архитектуры; прогресс — через milestones.

## Задание

- [ ] Создать workload OrderFlow в Well-Architected Tool, пройти столпы Security и Reliability полностью (остальные — в уроке 16).
- [ ] Записать документ ревью по шаблону, минимум 3 улучшения с владельцами.
- [ ] Прочитать Generative AI Lens (раздел best practices по Security и Operational Excellence) и составить 10 вопросов для будущей AI-функции OrderFlow — сохранить как черновик custom lens.
