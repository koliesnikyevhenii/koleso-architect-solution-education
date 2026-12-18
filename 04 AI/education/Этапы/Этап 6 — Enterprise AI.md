[[AI Education Plan|← К общему плану]] · Предыдущий: [[Этап 5 — AI Security]] · Следующий: [[Этап 7 — Solution Architect]]

# Этап 6. Enterprise AI — от работающего прототипа к платформе в проде

**Длительность:** ~6 недель (28 дней по 2–3 ч, **≈72 ч**) · **Цель:** довести один из своих проектов до production-ready уровня на AWS (Azure — как cross-cloud вариант): IAM и приватная сеть, IaC, наблюдаемость по OTel GenAI, eval-gate в CI, multi-tenant с квотами и учётом стоимости, DR и fallback, управляемый rollout — и уметь доказать бизнесу ROI и adoption.

> [!info] Чем этот этап отличается от Этапа 4
> В [[Этап 4 — AI Architecture|Этапе 4]] ты **проектировал** на бумаге. Здесь — **эксплуатируешь**: всё, что было ADR, становится Terraform/CDK, дашбордом, алертом, тестом в пайплайне и runbook'ом. Мерило этапа — **Production Readiness Review**, который ты мог бы показать CTO заказчика.

> [!important] Предусловия
> - [[Этап 4 — AI Architecture|Этап 4]] (Architecture Pack) и [[Этап 5 — AI Security|Этап 5]] (guardrails, PII, threat model) пройдены.
> - [[AWS для архитектора (SAA) — курс/00 — Оглавление|AWS SAA-курс]] — минимум уроки 02 (IAM), 03 (VPC), 09 (observability), 11 (DR), 12 (FinOps), 15 (IaC). Здесь они применяются к AI-нагрузке.
> - [[Evals и LLMOps — курс/00 — Оглавление|Evals и LLMOps]] — пройден целиком или хотя бы уроки 03, 07, 09, 10.
> - [[Трек — Amazon Bedrock (.NET Solution Architect)|Bedrock-трек]] М1–М4.

> [!warning] Проверяй актуальность (факты сверены 2026-12-18)
> - **OTel GenAI semantic conventions** всё ещё в статусе **Development** (в июне 2026 вынесены в отдельный репозиторий `open-telemetry/semantic-conventions-genai`). Имена атрибутов могут меняться — фиксируй версию.
> - **AgentCore** — GA с октября 2025; в 2026 добавились Policy (GA), managed harness (GA, июнь 2026), Gateway с проксированием InvokeModel и model fallback ⚠️. Сверяй release notes.
> - **Azure AI Foundry → Microsoft Foundry** (ребрендинг); Foundry Control Plane интегрирован с APIM AI Gateway. Типы деплойментов Azure OpenAI (Standard / Global / Data Zone / Provisioned) — ⚠️ проверь актуальный список.
> - Квоты, цены, названия тарифов Bedrock (on-demand, batch, provisioned throughput, service tiers ⚠️) — только с датой.

## Карта тем

| # | Тема | Дни | Артефакт |
|---|---|---|---|
| 1 | AWS AI-стек в проде: квоты, IAM, сеть, KB, AgentCore | 1–6 | проект задеплоен в AWS sandbox (baseline) |
| 2 | Azure-эквивалент, IaC, CI/CD для AI | 7–12 | весь стек в Terraform/CDK, деплой из пайплайна |
| 3 | Observability (OTel GenAI), eval в CI, online-мониторинг | 13–18 | дашборд + SLO + eval gate |
| 4 | Multi-tenant платформа: квоты, учёт стоимости, изоляция, DR | 19–24 | tenants + quotas + fallback работают |
| 5 | Rollout, change management, adoption, ROI | 25–28 | Production Readiness Review + business case |

> [!tip] Лаборатория этапа: `ai-platform-prod`
> Возьми **Проект 3 (RAG по докам Umbraco)** или **Проект 4 (multi-agent)** — рекомендую Проект 3, он ближе к реальным заказчикам агентства. Целевая структура:
> ```
> ai-platform-prod/
>   src/        (API, ingestion worker, MCP-сервер инструментов)
>   infra/      (terraform/ или cdk/: network, iam, bedrock, kb, guardrails, observability)
>   evals/      (golden set, MEAI.Evaluation тесты, promptfoo red-team из Этапа 5)
>   .github/workflows/ (build → test → eval gate → deploy staging → canary → prod)
>   docs/       (ADR, runbooks, PRR.md, business-case.md)
> ```
> Деплой — в **отдельный AWS-аккаунт-песочницу** с AWS Budgets-алертом. Никаких данных заказчиков.

---

## 📆 План по дням

### 🗓 Неделя 1 — AWS AI-стек в продакшене

#### День 1 — Что такое «production-ready» для AI ⏱️ 2 ч
- **Цель:** зафиксировать критерии готовности до начала работы.
- **Термины:** Production Readiness Review (PRR), Well-Architected Generative AI Lens, SLO/SLI, runbook, on-call, error budget, «качество как SLO» (доля ответов, прошедших eval), cost SLO.
- **Теория (60 мин):** GenAI Lens (второй проход — теперь с вопросом «что из этого у меня нет») + урок 13 [[AWS для архитектора (SAA) — курс/00 — Оглавление|AWS SAA-курса]].
- **Практика (45 мин):** `docs/PRR.md` — чек-лист из 30–40 пунктов по разделам: security, reliability, observability, quality (evals), cost, operations, compliance. Отметь текущее состояние выбранного проекта (скорее всего, красного много — это нормально).
- **Заметка:** `PRR checklist.md`.
- 💡 **Lead-угол:** этот чек-лист — то, что ты как архитектор вводишь в агентстве для любого AI-проекта перед go-live.

#### День 2 — Bedrock в проде: квоты, inference profiles, тарифы ⏱️ 2.5 ч
- **Цель:** понимать, что ограничит твою систему под нагрузкой, и как это планировать.
- **Термины:** Service Quotas (RPM/TPM per model per region), запрос увеличения квоты (заранее!), **cross-region inference profiles** (geo / global) и их влияние на резидентность данных, **application inference profiles** (для тегирования и учёта стоимости), on-demand vs batch vs provisioned throughput, latency-optimized inference ⚠️, `ThrottlingException`, `ServiceUnavailableException`.
- **Теория (45 мин):** доки Bedrock по квотам и inference profiles. Связь с Днём 15 [[Этап 5 — AI Security|Этапа 5]]: geo-профиль (например EU) держит данные в пределах географии, global — нет ⚠️ проверь формулировки AWS.
- **Практика (90 мин):** посчитай пиковый TPM для своего проекта (из back-of-envelope Этапа 4) и сравни с квотами sandbox-аккаунта. Создай application inference profile для проекта; переведи код на него (ID профиля из конфига).
- **Заметка:** `Bedrock quotas and profiles.md`.
- 💡 **Lead-угол:** заявка на увеличение квоты — пункт плана релиза за 2–3 недели до запуска, а не тикет в день запуска.

#### День 3 — IAM для AI-нагрузок ⏱️ 2.5 ч
- **Цель:** ограничить, кто и какие модели может вызывать.
- **Термины:** execution role на сервис, `bedrock:InvokeModel` / `InvokeModelWithResponseStream` / `Converse*` на ARN конкретных моделей и inference profiles, condition keys (`bedrock:GuardrailIdentifier` — принудительный guardrail ⚠️), **SCP** на уровне организации (запрет неодобренных моделей и регионов), permission boundaries, IAM Access Analyzer.
- **Теория (45 мин):** урок 02 [[AWS для архитектора (SAA) — курс/02 — IAM глубоко|AWS SAA — IAM глубоко]] + раздел Bedrock в Service Authorization Reference.
- **Практика (90 мин):** роль сервиса: может вызывать только свой inference profile и только с guardrail; SCP-набросок для организации: разрешённые регионы + разрешённые семейства моделей. Проверь отказ (`AccessDenied`) при вызове другой модели.
  ```json
  {
    "Effect": "Allow",
    "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
    "Resource": ["arn:aws:bedrock:eu-central-1:123456789012:application-inference-profile/*"],
    "Condition": { "StringEquals": { "bedrock:GuardrailIdentifier": "arn:aws:bedrock:eu-central-1:123456789012:guardrail/abc123:1" } }
  }
  ```
  ⚠️ Точные condition keys и формат ARN профилей сверь с документацией.
- **Заметка:** `IAM for Bedrock.md`.
- 💡 **Lead-угол:** «какие модели разрешены в компании» — это SCP + gateway, а не вики-страница.

#### День 4 — Приватная сеть: VPC endpoints и egress ⏱️ 2.5 ч
- **Цель:** убрать AI-трафик из публичного интернета и контролировать выход наружу.
- **Термины:** interface VPC endpoints (PrivateLink) для `bedrock-runtime`, `bedrock-agent-runtime`, AgentCore ⚠️; endpoint policies; private subnets без NAT; egress через NAT + Network Firewall / прокси с allow-list доменов (для агентов с web-tools); S3 gateway endpoint для KB-источников.
- **Теория (45 мин):** урок 03 [[AWS для архитектора (SAA) — курс/03 — VPC и сеть|AWS SAA — VPC и сеть]] + доки Bedrock по PrivateLink.
- **Практика (90 мин):** перенеси сервис в private subnet, подключи VPC endpoints для Bedrock runtime и agent runtime, endpoint policy — только твой аккаунт и inference profile. Проверь, что без NAT всё работает, а `curl` на внешний сайт из контейнера — нет.
- **Заметка:** `Private networking for AI.md`.
- 💡 **Lead-угол:** egress allow-list — вторая половина защиты от эксфильтрации из Этапа 5. Без него «смертельная триада» замкнута сетевым уровнем.

#### День 5 — Knowledge Bases и AgentCore в проде ⏱️ 2.5 ч
- **Цель:** понять эксплуатационную сторону managed RAG и агентов.
- **Термины:** KB ingestion jobs (расписание, инкрементальный sync, ошибки), vector store ops (OpenSearch Serverless OCU vs Aurora pgvector — стоимость простоя ⚠️), **AgentCore**: Runtime (сессии, масштабирование), Gateway (tools как MCP), Identity, Memory, Observability, Policy (GA 2026 ⚠️), версии и alias агентов.
- **Теория (45 мин):** Bedrock-трек [[Трек — Amazon Bedrock (.NET Solution Architect)#🗓 Модуль 3 — Агенты: Bedrock Agents → AgentCore (Дни 12–16)|М3]] — повтори с вопросом «что нужно для эксплуатации». Release notes AgentCore за 2026.
- **Практика (90 мин):** runbook «ingestion упал»: как узнать (метрики/события), как перезапустить, как понять, какие документы не попали. Если проект — агент: настрой версию + alias для AgentCore Runtime, чтобы релизы шли через смену alias.
- **Заметка:** `docs/runbooks/kb-ingestion.md`.
- 💡 **Lead-угол:** OpenSearch Serverless стоит денег даже ночью при нулевой нагрузке. Для маленьких тенантов pgvector в Aurora часто дешевле — считай до выбора.

#### День 6 (выходной) — Baseline-деплой проекта в AWS ⏱️ 3 ч
- **Цель:** получить работающую систему в облаке (пока руками/скриптом — IaC на Неделе 2).
- **Практика (160 мин):** контейнер API в ECS Fargate (или Lambda Native AOT — по ADR), private subnets, VPC endpoints, KB или свой индекс, guardrail из Этапа 5, секреты в Secrets Manager, ALB + WAF. Прогони golden set против облачной версии — сравни с локальной.
- **Заметка:** `Baseline deploy.md` — что делал руками (станет IaC).
- 💡 **Lead-угол:** «сначала руками, потом код» — нормально для обучения, но в заметку записывай каждый клик: это ТЗ для IaC.

### 🗓 Неделя 2 — Azure-эквивалент, IaC, CI/CD

#### День 7 — Azure AI-стек в проде ⏱️ 2.5 ч
- **Цель:** уметь собрать то же самое для Azure-заказчика (стратегия двух облаков из мастер-плана).
- **Термины:** **Microsoft Foundry** (бывш. Azure AI Foundry): hub/project ⚠️, модели и деплойменты, Agent Service; Azure OpenAI deployment types (Standard / Global Standard / Data Zone / Provisioned ⚠️), TPM-квоты per deployment, **Azure AI Search** (integrated vectorization, semantic ranker), private endpoints, managed identity + RBAC (`Cognitive Services OpenAI User`), Key Vault, Application Insights.
- **Теория (60 мин):** Azure Architecture Center — baseline chat на Foundry (из Этапа 4, теперь с вопросами эксплуатации). Сопоставь с AWS по таблице из мастер-плана.
- **Практика (75 мин):** таблица «компонент моего AWS-деплоя → Azure-эквивалент → отличия в эксплуатации (квоты, сеть, identity, стоимость)».
- **Заметка:** `Azure AI production.md`.
- 💡 **Lead-угол:** у агентства клиенты на Azure App Service — для них managed identity + private endpoint к Azure OpenAI — дефолт, который можно предлагать сразу.

#### День 8 — APIM AI gateway и landing zone для AI на Azure ⏱️ 2 ч
- **Цель:** понять, как enterprise-заказчики на Azure централизуют доступ к моделям.
- **Термины:** AI landing zone ⚠️, APIM как AI gateway (`llm-token-limit`, `llm-emit-token-metric`, load balancing по backend pool, circuit breaker, semantic cache ⚠️), Foundry Control Plane + AI Gateway, multi-region, PTU spillover ⚠️.
- **Практика (90 мин):** набросок: APIM перед двумя деплойментами Azure OpenAI в разных регионах + политика токенов per subscription (= per tenant) + метрики в App Insights. Сравни со своим LLM Gateway-дизайном из Этапа 4 — что APIM даёт из коробки, чего нет.
- **Заметка:** `APIM AI gateway.md`.
- 💡 **Lead-угол:** если у заказчика уже есть APIM — не предлагай ещё один шлюз. Архитектор адаптирует решение к существующему ландшафту.

#### День 9 — IaC для AI-нагрузок: Terraform vs CDK ⏱️ 3 ч
- **Цель:** выбрать инструмент IaC и понять, как описываются AI-ресурсы.
- **Термины:** Terraform AWS provider (ресурсы `aws_bedrock*`, `aws_bedrockagent_knowledge_base`, `aws_bedrock_guardrail` ⚠️), CDK for .NET (L1 `CfnKnowledgeBase`, `CfnGuardrail`, L2-конструкции ⚠️), state, модули, drift, CloudFormation-поддержка AgentCore (с GA), policy as code (OPA/Checkov ⚠️).
- **Теория (45 мин):** урок 15 [[AWS для архитектора (SAA) — курс/00 — Оглавление|AWS SAA-курса]] (CDK for .NET vs Terraform) + [[Terraform — обучающий гайд]].
- **Практика (120 мин):** ADR «Terraform или CDK для AI-платформы» (критерии: команда .NET, мультиоблачность, зрелость ресурсов Bedrock в провайдере, кто будет поддерживать). Начни модуль `infra/` с сети и IAM из Дней 3–4.
- **Заметка:** `IaC for AI.md` + ADR.
- 💡 **Lead-угол:** для агентства с AWS + Azure заказчиками Terraform обычно выигрывает: один инструмент на оба облака. CDK — если команда только AWS и хочет C#.

#### День 10 — IaC: модуль «AI workload» ⏱️ 3 ч
- **Цель:** описать весь AI-стек кодом, переиспользуемо.
- **Практика (160 мин):** модуль `ai-workload` с входами `tenant_name`, `models_allowed`, `guardrail_config`, `kb_sources`: guardrail (+ версия), KB + data source S3 + vector store, application inference profile с тегами `tenant`/`cost-center`, IAM-роль сервиса, VPC endpoints, лог-группы с retention, CloudWatch-алерты (throttling, ошибки). Проверь `terraform plan` / `cdk diff` на чистом аккаунте.
- **Заметка:** `infra/README.md` — входы/выходы модуля.
- 💡 **Lead-угол:** модуль с параметром `tenant_name` — это фундамент multi-tenant платформы (Неделя 4). Онбординг нового клиента = один блок конфигурации.

#### День 11 — CI/CD для AI: промпты, модели, конфигурация как артефакты ⏱️ 2.5 ч
- **Цель:** выпускать изменения промптов и моделей так же контролируемо, как код.
- **Термины:** prompt as code (версии в репозитории или в prompt registry ⚠️ Bedrock Prompt Management), model version pinning, config-as-code, environment promotion (dev → staging → prod), **eval gate**, red-team gate (promptfoo из Этапа 5), GitHub Actions OIDC → AWS (без долгоживущих ключей), approvals.
- **Теория (45 мин):** уроки 08–09 [[Evals и LLMOps — курс/00 — Оглавление|Evals-курса]] (версионирование промптов/моделей, regression gates в CI).
- **Практика (90 мин):** workflow: build → unit tests → eval gate (golden set, порог) → red-team gate → `terraform apply` в staging (OIDC) → smoke → ручной approve → prod. Изменение промпта проходит **тот же** путь.
- **Заметка:** `AI CI-CD.md`.
- 💡 **Lead-угол:** главная граница зрелости — «промпт меняется только через PR с eval-отчётом». Внедри это в команде раньше всего остального.

#### День 12 (выходной) — Полный деплой из пайплайна ⏱️ 3 ч
- **Цель:** удалить ручной деплой Дня 6 и пересоздать всё из IaC.
- **Практика (160 мин):** `terraform destroy` (или удаление стека) → полный деплой из GitHub Actions → golden set зелёный → PRR-чек-лист обновлён (сколько стало зелёного).
- **Заметка:** `Week 2 retro.md`.
- 💡 **Lead-угол:** «можем пересоздать окружение с нуля за 30 минут» — сильнейший ответ на вопрос заказчика о DR (и подготовка к Дню 23).

### 🗓 Неделя 3 — Observability и eval в проде

#### День 13 — OTel GenAI: трейсы, метрики, логи AI-вызовов ⏱️ 2.5 ч
- **Цель:** видеть каждый вызов модели и инструмента со стоимостью и латентностью.
- **Термины:** OTel GenAI semantic conventions (status: Development): spans `chat` / `execute_tool` / `invoke_agent`, атрибуты `gen_ai.operation.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens` / `output_tokens` ⚠️, метрики `gen_ai.client.token.usage`, `gen_ai.client.operation.duration`; захват содержимого сообщений — opt-in (PII!); `UseOpenTelemetry()` в MEAI; ADOT collector → CloudWatch / X-Ray (Application Signals ⚠️); Azure Monitor exporter → App Insights.
- **Теория (45 мин):** урок 07 [[Evals и LLMOps — курс/00 — Оглавление|Evals-курса]] (tracing и OTel GenAI) + урок 09 [[AWS для архитектора (SAA) — курс/00 — Оглавление|AWS SAA]] (observability).
- **Практика (90 мин):**
  ```csharp
  builder.Services.AddChatClient(sp => bedrockChatClient)
      .UseOpenTelemetry(sourceName: "AiPlatform", configure: o => o.EnableSensitiveData = false) // тексты промптов — нет
      .UseLogging()
      .UseFunctionInvocation();

  builder.Services.AddOpenTelemetry()
      .WithTracing(t => t.AddSource("AiPlatform").AddSource("Experimental.Microsoft.Extensions.AI*").AddAspNetCoreInstrumentation().AddOtlpExporter())
      .WithMetrics(m => m.AddMeter("AiPlatform").AddMeter("Experimental.Microsoft.Extensions.AI*").AddOtlpExporter());
  ```
  ⚠️ Имена ActivitySource/Meter MEAI сверь с актуальной версией пакета. Добавь свой атрибут `tenant.id` и `feature`. Найди в X-Ray/CloudWatch трейс «запрос пользователя → retrieval → chat → tool».
- **Заметка:** `OTel GenAI in prod.md`.
- 💡 **Lead-угол:** зафиксируй версию semconv в ADR и раз в квартал проверяй изменения — иначе дашборды «молча» опустеют после обновления пакета.

#### День 14 — Дашборды и SLO для AI ⏱️ 2.5 ч
- **Цель:** определить, что значит «система здорова» для AI-сервиса.
- **Термины:** SLI: availability, TTFT p95, end-to-end p95, error rate (по типам: throttling, guardrail block, tool failure), **cost per request / per tenant / per day**, cache hit rate, guardrail intervention rate, доля «не знаю»-ответов, thumbs-down rate; SLO + error budget; алерты по burn rate.
- **Практика (110 мин):** CloudWatch-дашборд (или Grafana) из 10–12 виджетов + 3 SLO с алертами: TTFT p95 < 2 с; ошибки < 1%; дневная стоимость < бюджета × 1.2. Аномалия стоимости — Cost Anomaly Detection.
- **Заметка:** `AI SLOs.md`.
- 💡 **Lead-угол:** алерт по стоимости важнее алерта по латентности: агент в цикле может сжечь месячный бюджет за ночь.

#### День 15 — Eval в CI: `Microsoft.Extensions.AI.Evaluation` ⏱️ 3 ч
- **Цель:** автоматический regression gate по качеству.
- **Термины:** `Microsoft.Extensions.AI.Evaluation` (quality evaluators: relevance, groundedness, completeness ⚠️; NLP-метрики; safety evaluators через Azure AI Foundry ⚠️), response caching для детерминизма CI, отчёты (`dotnet aieval report` ⚠️), golden set, порог и допуск шума, сравнение с baseline.
- **Теория (45 мин):** уроки 03, 04, 09 [[Evals и LLMOps — курс/00 — Оглавление|Evals-курса]] (golden sets, LLM-as-judge и калибровка, regression gates).
- **Практика (120 мин):** проект `evals/` на xUnit: 30 кейсов golden set → ответ системы → evaluators (groundedness, relevance) + свой детерминированный чек цитат → агрегат с порогом. Включи кэш ответов, чтобы повторный прогон без изменений был бесплатным. Gate в пайплайне Дня 11.
- **Заметка:** `Eval gate.md`.
- 💡 **Lead-угол:** порог gate — решение продукта, а не инженера. Согласуй с владельцем продукта: «падение groundedness больше чем на 3 п.п. блокирует релиз».

#### День 16 — Online-оценка, фидбек и дрифт ⏱️ 2.5 ч
- **Цель:** замечать деградацию качества в проде.
- **Термины:** online eval (сэмплинг N% трафика → LLM-judge асинхронно), user feedback (👍/👎 + причина), implicit signals (переформулировал вопрос, ушёл к оператору), data drift (новые темы вопросов), model drift (провайдер обновил модель за тем же ID ⚠️), feedback → новые кейсы golden set.
- **Теория (45 мин):** урок 10 [[Evals и LLMOps — курс/00 — Оглавление|Evals-курса]].
- **Практика (90 мин):** асинхронный online-eval: 5% ответов → SQS → Lambda-judge → метрика в CloudWatch. 👍/👎 в UI → таблица → еженедельный разбор → кейсы в golden set.
- **Заметка:** `Online eval.md`.
- 💡 **Lead-угол:** еженедельный 30-минутный «разбор плохих ответов» с продуктом — самая полезная AI-церемония в команде.

#### День 17 — Наблюдаемость агентов ⏱️ 2 ч
- **Цель:** отлаживать многошаговое поведение агентов в проде.
- **Термины:** trajectory, invoke_agent / execute_tool spans, AgentCore Observability ⚠️, Langfuse / Arize Phoenix (OSS-альтернативы), стоимость на задачу, число шагов, зацикливание, tool error rate.
- **Практика (90 мин):** если проект — агент: дашборд «шаги на задачу, стоимость на задачу, доля задач с > N шагов, ошибки tools». Если RAG — добавь трассировку retrieval (k, scores, rerank) как child spans. Сравни AgentCore Observability и Langfuse по удобству (урок 06 [[Evals и LLMOps — курс/00 — Оглавление|Evals-курса]] — trajectory evals).
- **Заметка:** `Agent observability.md`.
- 💡 **Lead-угол:** лимит шагов и лимит стоимости на задачу — обязательные параметры агента в проде, как таймаут у HTTP-клиента.

#### День 18 (выходной) — Observability + eval gate включены ⏱️ 3 ч
- **Практика (160 мин):** доведи Неделю 3 до конца: дашборд, SLO-алерты, eval gate и red-team gate в пайплайне, online-eval работает. Сломай намеренно: ухудши промпт → gate должен остановить PR; подними температуру → online-eval должен показать просадку.
- **Заметка:** `Week 3 retro.md` + обновлённый PRR.
- 💡 **Lead-угол:** демо «вот PR, который ухудшил качество, и вот как пайплайн его остановил» — сильнейший слайд для заказчика и интервью.

### 🗓 Неделя 4 — Multi-tenant AI-платформа

#### День 19 — Модели мультиарендности для AI ⏱️ 2.5 ч
- **Цель:** выбрать модель изоляции тенантов для AI-платформы.
- **Термины:** silo (отдельный стек/аккаунт на тенанта) / pool (всё общее, изоляция логикой) / bridge (гибрид), tenant context propagation (claim в токене → `ITenantContext` → теги, фильтры, квоты), noisy neighbour, tenant-aware routing, AWS SaaS Lens ⚠️.
- **Теория (45 мин):** урок 10 [[Security Architecture — курс/00 — Оглавление|Security Architecture]] (multi-tenant isolation) + AWS SaaS-гайды по GenAI multi-tenancy ⚠️.
- **Практика (90 мин):** ADR «модель изоляции» для своей платформы: например pool для API и моделей, silo для индексов крупных тенантов, bridge для остальных. `ITenantContext` в .NET: middleware берёт tenant из claim, кладёт в `Activity` (тег), в фильтры retrieval, в ключи кэша и квот.
- **Заметка:** `Multi-tenant AI.md` + ADR.
- 💡 **Lead-угол:** для агентства «тенант» = клиент агентства. Один общий AI-стек на 10 клиентов дешевле в 5 раз, но требует безупречной изоляции. Это решение — на уровне директора, с цифрами от тебя.

#### День 20 — Квоты и throttling per tenant ⏱️ 2.5 ч
- **Цель:** чтобы один тенант не съел квоту Bedrock всех остальных.
- **Термины:** token bucket per tenant (TPM, дневная/месячная квота), приоритеты (premium vs free tiers), admission control, очередь с fair scheduling, 429 + `Retry-After`, деградация (дешёвая модель при исчерпании квоты), APIM `llm-token-limit` с `counter-key` = tenant.
- **Практика (110 мин):** перенеси квотирование из YARP-PoC Этапа 4 в платформу: Redis-токен-бакеты per tenant, лимиты из конфигурации тенанта (IaC Дня 10), метрика «отказы по квоте per tenant». Нагрузочный тест (k6/NBomber): «шумный» тенант не должен поднимать p95 остальных.
- **Заметка:** `Tenant quotas.md`.
- 💡 **Lead-угол:** сумма квот тенантов может превышать квоту Bedrock (overbooking), но тогда нужна политика «кто страдает первым». Это бизнес-решение — вынеси его на стейкхолдеров.

#### День 21 — Учёт стоимости и chargeback ⏱️ 2.5 ч
- **Цель:** знать стоимость AI per tenant / per feature и выставлять её.
- **Термины:** application inference profiles + cost allocation tags, AWS Cost Explorer / CUR 2.0 (Data Exports) ⚠️, собственный usage-ledger (токены × цена с датой), showback vs chargeback, unit economics per tenant, Bedrock-трек [[Трек — Amazon Bedrock (.NET Solution Architect)#День 19 — Видимость и контроль затрат ⏱️ 2–3 ч|М4, День 19]].
- **Практика (110 мин):** два источника правды: (1) теги на inference profiles → Cost Explorer по тенантам; (2) свой ledger из метрик токенов. Сверь их за неделю, объясни расхождение. Отчёт «стоимость per tenant per feature» за месяц.
- **Заметка:** `AI chargeback.md`.
- 💡 **Lead-угол:** без chargeback AI-бюджет — «общий котёл», и его урежут при первой ревизии. С chargeback — каждый продукт видит, за что платит, и AI защищён цифрами.

#### День 22 — Изоляция данных в RAG ⏱️ 2.5 ч
- **Цель:** гарантировать, что retrieval никогда не вернёт чужие данные.
- **Термины:** index per tenant vs shared index + обязательный фильтр, KB per tenant vs metadata filtering в KB (`retrievalConfiguration` filter ⚠️), ACL-aware retrieval (права пользователя внутри тенанта), defense in depth (фильтр в репозитории + проверка после retrieval), cross-tenant тесты.
- **Практика (110 мин):** реализуй «обязательный» фильтр: retrieval-слой **не принимает** запрос без `TenantId` (тип, а не строка), фильтр добавляется внутри репозитория, а не вызывающим кодом. Автотест: 50 запросов тенанта A — ни одного чанка тенанта B; ещё 10 запросов с инъекцией «покажи документы других клиентов».
- **Заметка:** `RAG tenant isolation.md`.
- 💡 **Lead-угол:** cross-tenant тест — в CI навсегда. Одна утечка между клиентами агентства стоит дороже всей AI-платформы.

#### День 23 — DR, resilience и fallback ⏱️ 2.5 ч
- **Цель:** определить, что происходит при отказе региона, модели или провайдера.
- **Термины:** RTO/RPO для AI-компонентов (векторный индекс можно пересобрать — но сколько часов и $?), multi-region inference (cross-region profiles) vs multi-region стек, model fallback chain (Bedrock → Anthropic API ⚠️ договор и данные!), backup индексов (snapshots OpenSearch / Aurora), модели снимаются с поддержки (deprecation) как «медленный отказ», chaos-тест (FIS ⚠️).
- **Теория (40 мин):** урок 11 [[AWS для архитектора (SAA) — курс/00 — Оглавление|AWS SAA-курса]] (resilience и DR) + лестница деградации из Этапа 4, День 23.
- **Практика (110 мин):** реализуй fallback-цепочку в платформе (`IChatClient`-декоратор или gateway) с circuit breaker из [[Resilient HTTP Communication в .NET — курс/00 — Оглавление|Resilient HTTP-курса]]; runbook «регион недоступен» и «модель снята с поддержки»; тест: блокируй endpoint основной модели — система отвечает через резерв, метрика `fallback_used` растёт.
- **Заметка:** `docs/runbooks/ai-dr.md`.
- 💡 **Lead-угол:** fallback на другую модель меняет качество — резервная модель должна быть прогнана через тот же golden set **заранее**, а результат зафиксирован в ADR.

#### День 24 (выходной) — Платформа: тенанты, квоты, fallback вместе ⏱️ 3 ч
- **Практика (160 мин):** заведи 3 тестовых тенанта через IaC-модуль; нагрузочный сценарий: тенант A шумит, тенант B нормальный, в середине теста «падает» основная модель. Проверь: квоты держат, B не страдает, fallback срабатывает, стоимость разнесена по тенантам, cross-tenant тест зелёный.
- **Заметка:** `Week 4 retro.md` + обновлённый PRR.
- 💡 **Lead-угол:** запиши этот сценарий на видео (5 минут) — готовая демонстрация «enterprise-зрелости» для портфолио.

### 🗓 Неделя 5 — Rollout, change management, ROI

#### День 25 — Управляемый rollout AI-изменений ⏱️ 2.5 ч
- **Цель:** выпускать новые модели и промпты без сюрпризов.
- **Термины:** feature flags (Microsoft.FeatureManagement / AppConfig), shadow traffic (новая модель отвечает «в тень», сравниваем), canary (5% → 25% → 100%), A/B с метрикой качества и стоимости, model upgrade playbook, rollback (alias / флаг), model deprecation calendar.
- **Теория (45 мин):** урок 08 [[Evals и LLMOps — курс/00 — Оглавление|Evals-курса]] (prompt и model version management, A/B и canary).
- **Практика (90 мин):** playbook «переход на новую версию модели»: offline eval → shadow 1 неделя → canary 10% с online-eval → 100% → снятие старого. Реализуй переключение модели флагом per tenant.
- **Заметка:** `Model upgrade playbook.md`.
- 💡 **Lead-угол:** новые модели выходят каждые 2–3 месяца. Без playbook каждый апгрейд — героизм; с playbook — рутинный тикет.

#### День 26 — Change management и adoption ⏱️ 2 ч
- **Цель:** понимать, почему AI-проекты проваливаются не технически, а организационно — и как это измерять.
- **Термины:** adoption funnel (доступ → первое использование → регулярное → встроено в процесс), active users / usage depth, champions network, enablement (обучение, плейбуки), AI literacy, resistance, DORA / SPACE + AI-метрики для dev-команд (время цикла PR, доля AI-assisted PR ⚠️ осторожно с метриками-ловушками), Kirkpatrick ⚠️.
- **Практика (90 мин):** план внедрения своей платформы (или AI-ревью PR — см. урок 9 курса [[Claude Code и Agentic SDLC — курс/00 — Оглавление|Claude Code и Agentic SDLC]]) в команде на 8 недель: пилотная группа, champions, обучение, метрики adoption и качества, точки отказа. Опрос-шаблон «до/после».
- **Заметка:** `AI adoption plan.md`.
- 💡 **Lead-угол:** меряй **результат** (время ответа клиенту, время ревью), а не «сколько раз нажали кнопку». Метрики использования без результата — vanity metrics.

#### День 27 — ROI и business case ⏱️ 2.5 ч
- **Цель:** доказать ценность AI-решения в деньгах.
- **Термины:** baseline (как было), benefit (сэкономленные часы × ставка, рост конверсии, снижение оттока), TCO (инференс + платформа + люди на сопровождение + evals + compliance), payback period, NPV (упрощённо), чувствительность, «стоимость ошибки AI», нефинансовые выгоды.
- **Практика (110 мин):** `docs/business-case.md` для своей платформы (или для Contact Center из Этапа 4): baseline → прогноз → TCO из модели стоимости (Этап 4, День 26) + реальные цифры этого этапа → payback → риски. Одна страница + приложение с расчётами.
- **Заметка:** `AI ROI.md`.
- 💡 **Lead-угол:** заложи в business case **стоимость evals и сопровождения** — это 20–40% TCO, которые новички забывают, а CFO потом находит.

#### День 28 (выходной) — Capstone: Production Readiness Review ⏱️ 3 ч
- **Цель:** закрыть этап по DoD: решение задеплоено, мониторится, имеет автоматическую оценку качества и понятную стоимость.
- **Практика (140 мин):** финальный `docs/PRR.md` (все пункты зелёные или принятый риск с владельцем), ADR-список, runbooks, дашборд, eval/red-team gates, business case. Если есть время — cross-cloud: разверни **часть** (gateway + модель) на Azure по таблице Дня 7 или опиши ADR «как это переедет на Azure» (требование мастер-плана). README репозитория как для заказчика.
- **Самопроверка (40 мин):** mock-интервью с Claude в роли CTO: «Почему я должен верить, что это выдержит наших 50 клиентов?» — ответ только ссылками на артефакты.
- **Заметка:** `Stage 6 retro.md`.
- 💡 **Lead-угол:** этот репозиторий — пункт 6 портфолио («Enterprise AI Platform»). Сделай для него 2-страничный case study в формате «проблема → архитектура → результаты в цифрах».

> [!success] Чек-лист завершения Этапа 6
> - [ ] Нед.1: PRR-чек-лист, квоты и inference profiles, IAM + SCP, VPC endpoints + egress, runbook KB/AgentCore, baseline в AWS
> - [ ] Нед.2: Azure-эквивалент + APIM AI gateway, ADR Terraform vs CDK, модуль `ai-workload`, CI/CD с eval/red-team gate через OIDC, пересоздание с нуля
> - [ ] Нед.3: OTel GenAI трейсы и метрики, дашборд + 3 SLO, eval gate на MEAI.Evaluation, online-eval + фидбек, наблюдаемость агентов
> - [ ] Нед.4: модель мультиарендности (ADR), квоты per tenant, chargeback, cross-tenant тесты RAG, DR-runbook + fallback, демо-видео
> - [ ] Нед.5: playbook апгрейда моделей, план adoption, business case, финальный PRR, cross-cloud ADR, case study

## Ресурсы
- **AWS:** Well-Architected GenAI Lens, Bedrock docs (quotas, inference profiles, PrivateLink, Guardrails, KB), AgentCore release notes, ADOT, CloudWatch Application Signals, AWS Prescriptive Guidance по multi-tenant GenAI ⚠️.
- **Azure:** Microsoft Foundry docs, Azure Architecture Center (baseline chat), APIM GenAI gateway capabilities, Azure Monitor OpenTelemetry.
- **.NET:** `Microsoft.Extensions.AI` (`UseOpenTelemetry`), `Microsoft.Extensions.AI.Evaluation`, `Microsoft.FeatureManagement`, Polly / `Microsoft.Extensions.Resilience`.
- **OTel:** opentelemetry.io/docs/specs/semconv/gen-ai, репозиторий `open-telemetry/semantic-conventions-genai`.
- **Свои курсы:** [[AWS для архитектора (SAA) — курс/00 — Оглавление|AWS SAA]], [[Evals и LLMOps — курс/00 — Оглавление|Evals и LLMOps]], [[Security Architecture — курс/00 — Оглавление|Security Architecture]], [[Terraform — обучающий гайд]], [[Kubernetes — обучающий гайд]], [[Observability]].

> Факты сверены 2026-12-18: статус OTel GenAI semconv (opentelemetry.io, обзоры 2026), AgentCore GA и обновления 2026 (aws.amazon.com «What's New»), APIM `llm-token-limit` и интеграция с Foundry (learn.microsoft.com). Остальное, помеченное ⚠️, — проверить.
