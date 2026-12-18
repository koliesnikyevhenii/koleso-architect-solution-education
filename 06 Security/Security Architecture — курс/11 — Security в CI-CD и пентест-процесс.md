[[10 — Multi-tenant Isolation|← Урок 10]] · [[00 — Оглавление|Оглавление]] · Следующий: [[12 — Security Review Checklist архитектора]]

# Урок 11 — Security в CI/CD и пентест-процесс

> [!summary] Коротко
> Автоматические проверки в пайплайне ловят **известные классы** проблем дёшево и рано: secret scanning, SCA, SAST, IaC/container scanning, DAST baseline. Пентест находит то, что автоматика не видит: бизнес-логику, авторизацию, цепочки атак. Задача архитектора — выстроить **цикл**: требования (ASVS) → автоматика в CI → пентест по тому же scope → triage → фиксы с регрессионными тестами → обновлённые чек-листы уязвимостей и threat model. Без последнего шага агентство чинит одни и те же находки в каждом проекте.

## Цель

Собрать security-этапы пайплайна для проекта агентства с понятными правилами «что блокирует merge», и описать пентест-процесс от scoping до retest и обучения команды.

## Термины

- **SAST** — анализ исходников (CodeQL, Semgrep, SonarQube, Roslyn-анализаторы).
- **SCA** — анализ зависимостей (NuGetAudit, Dependabot, Snyk, OWASP Dependency-Check).
- **DAST** — анализ работающего приложения снаружи (ZAP, Burp Suite).
- **IaC scanning** — проверка Bicep/Terraform/Dockerfile (Checkov, Trivy config, PSRule for Azure).
- **Secret scanning / push protection** — поиск секретов в коммитах; блокировка push.
- **Quality gate** — условие, при котором пайплайн падает.
- **Rules of engagement** — договорённость с пентестерами: scope, окна, запрещённые действия, контакты.
- **CVSS** — шкала критичности уязвимости (v4.0 — текущая версия ⚠️).
- **Retest** — проверка пентестером, что находка действительно закрыта.

## Теория

### Что, где и когда в пайплайне

Здесь — не обзор категорий инструментов, а как их разложить по этапам и что делать блокирующим.

```mermaid
flowchart LR
    subgraph Dev[Разработчик]
      PC[pre-commit:<br/>gitleaks] --> PUSH[push protection<br/>платформы]
    end
    subgraph PR[Pull request — быстро, < 10 мин]
      SCA[SCA: NuGetAudit,<br/>npm audit]
      SAST[SAST: CodeQL / Semgrep<br/>diff-aware]
      IAC[IaC: Checkov /<br/>PSRule]
      SEC[Secret scan<br/>по diff]
    end
    subgraph Main[main / nightly]
      IMG[Container scan:<br/>Trivy]
      SBOM[SBOM + provenance]
      DAST[DAST baseline:<br/>ZAP на staging]
    end
    subgraph Release[Перед релизом]
      PT[Пентест<br/>ручной]
    end
    PUSH --> PR --> Main --> Release
    PT -. находки .-> BACK[Backlog + регресс-тесты<br/>+ Vulnerabilities + threat model]
```

### Политика блокировки

| Проверка | Блокирует merge | Не блокирует, но создаёт задачу |
|---|---|---|
| Секрет в diff | Всегда | — |
| SCA | Critical/High с доступным фиксом | Moderate; High без фикса (VEX/accept с датой) |
| SAST | Новые High в изменённом коде | Существующий долг (baseline) |
| IaC | Публичный доступ к данным, отсутствие TLS, открытые порты 0.0.0.0/0 | Рекомендации по тегам, логам |
| DAST baseline | — (на staging, после merge) | Все находки → triage |

Главное правило: **блокировать только то, что точно надо чинить сейчас**, иначе команда научится обходить gate. Существующий долг фиксируется baseline'ом и гасится плановыми задачами.

### Пентест-процесс в агентстве

| Этап | Что делает архитектор/лид |
|---|---|
| 1. Scoping | Даёт пентестерам threat model (урок 2), ASVS-срез (урок 4), список ролей и интеграций. Scope: домены, API, backoffice, AI-чат, мобильное приложение |
| 2. Rules of engagement | Окна, staging vs prod, запрет DoS/социнженерии (если не заказано), контакты на случай критичной находки |
| 3. Подготовка стенда | Staging = прод по конфигурации (headers, WAF, auth), тестовые учётки каждой роли, синтетические данные, отключённые реальные интеграции (платежи, SMS) |
| 4. Тест | Канал для срочных находок (critical — сразу, не в отчёте через 2 недели) |
| 5. Triage | Каждая находка: подтвердить, CVSS + контекст бизнеса, owner, срок. Ложные срабатывания — с обоснованием |
| 6. Fix | Фикс + **регрессионный тест** + проверка «где ещё такое же» по всем проектам агентства |
| 7. Retest | Пентестер подтверждает закрытие; отчёт о retest — клиенту |
| 8. Learn | Новые классы — в командный чек-лист уязвимостей (🔴 для повторяющихся), в шаблон проекта и в ASVS-срез; обновить threat model |

SLA на фиксы (пример): Critical — 72 ч, High — 2 недели, Medium — до следующего релиза, Low — backlog/accept.

## Практика

GitHub Actions — PR-проверки (на Bitbucket Pipelines — те же инструменты в Docker-шагах):

```yaml
name: security-pr
on: pull_request
permissions: { contents: read, security-events: write }
jobs:
  secrets:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@<sha>
        with: { fetch-depth: 0 }
      - uses: gitleaks/gitleaks-action@<sha>          # ⚠️ для организаций нужна лицензия gitleaks-action
  codeql:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@<sha>
      - uses: github/codeql-action/init@<sha>
        with: { languages: "csharp, javascript-typescript", queries: security-extended }
      - run: dotnet build -c Release
      - uses: github/codeql-action/analyze@<sha>
  iac:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@<sha>
      - run: |
          pip install checkov
          checkov -d infra --framework bicep,terraform,dockerfile --soft-fail-on LOW,MEDIUM
```

Roslyn security-правила прямо в билде (бесплатно, без внешних сервисов):

```xml
<PropertyGroup>
  <AnalysisMode>Recommended</AnalysisMode>
  <EnforceCodeStyleInBuild>true</EnforceCodeStyleInBuild>
</PropertyGroup>
<!-- .editorconfig: dotnet_diagnostic.CA2100.severity = error   (SQL из строк)
                    dotnet_diagnostic.CA5350.severity = error   (слабые алгоритмы)
                    dotnet_diagnostic.CA5351.severity = error   (MD5/DES) -->
```

DAST baseline на staging после деплоя (ZAP в Docker, пассивное сканирование):

```bash
docker run --rm -v "$PWD:/zap/wrk" ghcr.io/zaproxy/zaproxy:stable \
  zap-baseline.py -t https://staging.portal.example.com -r zap-report.html -c zap-rules.conf
# zap-rules.conf: какие правила WARN/FAIL/IGNORE — храним в репо, изменения через PR
```

Шаблон triage находки пентеста (`docs/security/pentest-2026-q1.md`):

```markdown
| ID | Находка | CVSS | Контекст | Решение | Owner | Срок | Регресс-тест | Retest |
|---|---|---|---|---|---|---|---|---|
| PT-04 | IDOR в /api/orders/{id} | 7.5 | PII членов, эксплуатируется любым членом | Fix: OrderOwnerHandler | BE lead | 72 ч | OrdersAuthorizationTests | ✅ |
| PT-09 | Server: Kestrel в заголовках | 3.1 | Fingerprinting | Fix: AddServerHeader=false | DevOps | релиз | HeadersTests | ✅ |
| PT-11 | Отсутствует CSP | 4.3 | Rich text из Umbraco RTE | Fix: CSP report-only → enforce | FE lead | 2 нед | ZAP rule 10038 | ⏳ |
```

## Грабли

> [!warning] SAST на 2000 находок в первый день
> Включённый на легаси-проекте SAST без baseline — шум, который выключат через неделю. Baseline + блокировка только новых.

> [!warning] Пентест на стенде, не похожем на прод
> Staging без WAF, с dev-конфигом и Swagger — отчёт полон находок, неактуальных для прода, и пропускает реальные. Конфигурация staging = прод.

> [!warning] Фикс без регрессионного теста
> Через полгода рефакторинг возвращает уязвимость; следующий пентест находит то же самое — репутационный удар для агентства.

> [!warning] `pull_request_target` с чекаутом кода PR
> Запускает недоверенный код форка с секретами репозитория. Не использовать для билда кода из PR.

> [!warning] AI-генерированный код без security-ревью
> Агенты охотно пишут `Html.Raw`, сырой SQL и `AllowAnyOrigin`. Включи security-правила в `REVIEW.md`/инструкции агента и не снижай gate для «сгенерированного».

## 💡 Архитектор-угол

Ценность для агентства — **межпроектная**: собери статистику находок пентестов по всем проектам за год. Повторяющиеся классы (типично: IDOR, XSS, information leakage, misconfiguration) — сигнал, что их надо закрыть в **шаблоне проекта**, а не в каждом проекте заново. Метрики для руководства: число находок High+ на проект, время до фикса, доля повторных. Это превращает пентест из «экзамена» в процесс улучшения платформы.

## Самопроверка

> [!question]- Чем SAST, SCA и DAST отличаются по объекту анализа?
> SAST — исходный код без запуска; SCA — сторонние зависимости; DAST — работающее приложение снаружи.

> [!question]- Почему не стоит блокировать merge по всем находкам SAST?
> Существующий долг и ложные срабатывания блокируют работу; команда начнёт обходить gate. Блокируются новые High, долг — через baseline и плановые задачи.

> [!question]- Что архитектор передаёт пентестерам до теста?
> Threat model, ASVS-срез, список ролей/интеграций, scope, rules of engagement, тестовые учётки, описание стенда.

> [!question]- Какие шаги идут после получения отчёта?
> Triage (подтверждение, CVSS + контекст, owner, срок) → фикс + регрессионный тест + поиск аналогов → retest → обновление чек-листов, шаблона и threat model.

> [!question]- Почему staging для пентеста должен совпадать с продом по конфигурации?
> Иначе находки нерелевантны (Swagger, dev-ошибки) или пропускаются реальные (WAF, headers, auth-настройки прода).

## Задание

- [ ] Добавь в CI лабы: gitleaks, CodeQL (или Semgrep), Checkov, NuGetAudit, Trivy по образу, ZAP baseline на staging.
- [ ] Запиши политику блокировки в `docs/security/ci-gates.md`.
- [ ] Подготовь пакет для пентестеров: scope, rules of engagement, учётки ролей, threat model, ASVS-срез.
- [ ] Возьми 3 реальные находки из своих пентест-отчётов (или типовые: IDOR, XSS, information leakage) и для каждой напиши регрессионный тест в лабе.
