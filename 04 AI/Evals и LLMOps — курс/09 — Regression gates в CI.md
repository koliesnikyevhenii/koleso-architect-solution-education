[[08 — Prompt и model version management|← Урок 8]] · [[00 — Оглавление|Оглавление]] · Следующий: [[10 — Online-мониторинг, drift и feedback loops]]

# Урок 9 — Regression gates в CI

> [!summary] Коротко
> Regression gate — шаг CI, который запускает evals на PR, сравнивает с **baseline** главной ветки и **блокирует merge**, если качество упало сильнее допустимого. Сложности две: это **дорого** (токены, минуты) и **шумно** (недетерминизм). Решения: многоуровневые наборы (быстрый deterministic на каждый PR, судьи — только если затронуты промпты/RAG, полный набор — nightly через Batches), кэш ответов, триггеры по путям, пороги с допуском и **статистика** вместо «упало на 1 кейс — красный». Отчёт — артефакт сборки и комментарий в PR.

## Цель

Построить для EvalLab CI-гейт на GitHub Actions и Bitbucket Pipelines: что запускать когда, как хранить baseline, как сравнивать с учётом шума, как показывать результат в PR и сколько это стоит.

## Термины

- **Baseline** — метрики последнего зелёного прогона на `main` для той же версии golden set.
- **Tolerance** — допустимое падение метрики (например, −2 п.п.) до блокировки.
- **Hard invariant** — метрика без допуска (100%): например, «нет утечки системного промпта», «ответ — валидный JSON».
- **Flaky eval** — кейс, меняющий исход между прогонами без изменений.
- **McNemar / paired bootstrap** — статистические тесты для сравнения двух версий на **одних и тех же** кейсах.
- **Path filter** — запуск дорогих evals только при изменении `prompts/**`, `src/UmbracoRag.Core/**`, `evals/**`.
- **Eval budget** — лимит стоимости прогона, при превышении прогон прерывается.

## Теория

### Уровни прогонов

```mermaid
flowchart LR
    PR["Pull request"] --> L1["L1: deterministic<br/>~150 кейсов, кэш<br/>каждый PR, ~3 мин"]
    PR -- "изменены prompts/**, Core/**, evals/**" --> L2["L2: + judges<br/>regression set<br/>~$1–3, ~10 мин"]
    L1 & L2 --> G{"Gate:<br/>инварианты 100%,<br/>метрики ≥ baseline − tol,<br/>stat-тест"}
    G -- pass --> M["Merge"]
    G -- fail --> C["Комментарий в PR<br/>+ HTML-отчёт"]
    N["Nightly main"] --> L3["L3: полный набор + capability<br/>Message Batches (−50%), k=3"]
    L3 --> B["Обновить baseline<br/>+ тренд"]
```

### Как сравнивать, чтобы не было шума

1. **Одни и те же кейсы** (парное сравнение) — PR против baseline на той же версии golden set.
2. **Инварианты** — без допуска: любой провал = красный (injection, формат, запрещённые tools).
3. **Агрегаты** — допуск: `faithfulness_pr ≥ faithfulness_base − 0.02`.
4. **Статистика для бинарных метрик**: McNemar смотрит только на **несогласные** кейсы: `b` — было pass, стало fail; `c` — было fail, стало pass. При малых `b + c` используй точный биномиальный тест; если `b` значимо больше `c` — регрессия.
5. **Флаки**: кейс, который в nightly с k = 3 даёт разные исходы, помечается `flaky` и не блокирует (но показывается); цель — чинить рубрику/кейс.
6. **Новые провалы по ID** в отчёте: «стали падать: faq-0042, he-0011» — это то, что ревьюер читает первым.

### Стоимость CI и как её держать

| Приём | Эффект |
|---|---|
| Response caching MEAI (кэш в артефакте/кэше CI по ключу ветки) | Неизменённые кейсы не вызывают модель вовсе |
| Path filters | Правка README не тратит токены |
| L1 без судей на каждом PR | Секунды и центы |
| Nightly через Message Batches | −50% на всех токенах, включая кэш |
| Prompt caching в SUT и судье (урок 11) | Повторяющийся префикс рубрики/системного промпта дешевле |
| Eval budget в коде | Защита от «бесконечного» прогона при баге |

Ориентир: 150 кейсов × (SUT Sonnet + 2 судьи Opus) ≈ 450 вызовов; с кэшем на PR, меняющем один промпт, реально новых — все 150 SUT-вызовов и судьи к ним. Считай на своих числах по usage из трейсов.

### Секреты и форки

- `ANTHROPIC_API_KEY` (или AWS-роль для Bedrock через OIDC) — секрет CI. **Не запускай** L2 для PR из форков с доступом к секретам.
- В Bitbucket — Repository/Deployment variables (secured); на AWS — OIDC-роль вместо ключей.

## Практика

Консольный «gate» поверх результатов (сравнение с baseline):

```csharp
public sealed record MetricRow(string CaseId, string Metric, double Value, bool Failed);
public sealed record GateRule(string Metric, double Tolerance, bool HardInvariant);

public static class Gate
{
    public static (bool Pass, List<string> Messages) Check(
        IReadOnlyList<MetricRow> pr, IReadOnlyList<MetricRow> baseline, IEnumerable<GateRule> rules)
    {
        var msgs = new List<string>(); bool pass = true;
        foreach (var rule in rules)
        {
            var p = pr.Where(r => r.Metric == rule.Metric).ToDictionary(r => r.CaseId);
            var b = baseline.Where(r => r.Metric == rule.Metric).ToDictionary(r => r.CaseId);
            var common = p.Keys.Intersect(b.Keys).ToList();

            if (rule.HardInvariant && p.Values.Any(r => r.Failed))
            { pass = false; msgs.Add($"❌ {rule.Metric}: invariant broken in {string.Join(", ", p.Values.Where(r => r.Failed).Select(r => r.CaseId))}"); continue; }

            double avgP = common.Average(id => p[id].Value), avgB = common.Average(id => b[id].Value);
            int broke = common.Count(id => !b[id].Failed && p[id].Failed);     // b в McNemar
            int fixedN = common.Count(id => b[id].Failed && !p[id].Failed);    // c
            double pValue = ExactBinomialOneSided(broke, broke + fixedN);

            bool regress = avgP < avgB - rule.Tolerance && pValue < 0.05;
            if (regress) pass = false;
            msgs.Add($"{(regress ? "❌" : "✅")} {rule.Metric}: {avgB:F3} → {avgP:F3} (broke {broke}, fixed {fixedN}, p={pValue:F3})");
        }
        return (pass, msgs);
    }

    // P(X ≥ broke) при X ~ Bin(n, 0.5): вероятность увидеть столько «сломанных» случайно
    static double ExactBinomialOneSided(int k, int n)
    {
        if (n == 0) return 1;
        double sum = 0;
        for (int i = k; i <= n; i++) sum += Math.Exp(LogChoose(n, i) - n * Math.Log(2));
        return Math.Min(1, sum);
    }
    static double LogChoose(int n, int k) => LogFact(n) - LogFact(k) - LogFact(n - k);
    static double LogFact(int n) { double s = 0; for (int i = 2; i <= n; i++) s += Math.Log(i); return s; }
}
```

GitHub Actions (`.github/workflows/evals.yml`):

```yaml
name: evals
on:
  pull_request:
    paths: ["prompts/**", "src/UmbracoRag.Core/**", "evals/**", "src/UmbracoRag.Evals/**"]
  schedule: [{ cron: "0 2 * * *" }]

jobs:
  evals:
    runs-on: ubuntu-latest
    if: github.event.pull_request.head.repo.full_name == github.repository || github.event_name == 'schedule'
    env:
      ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
      EVAL_EXECUTION: ${{ github.run_id }}
      EVAL_LEVEL: ${{ github.event_name == 'schedule' && 'L3' || 'L2' }}
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-dotnet@v4
        with: { dotnet-version: "10.0.x" }
      - uses: actions/cache@v4                       # кэш ответов LLM между прогонами
        with:
          path: evals/results/cache
          key: llm-cache-${{ hashFiles('prompts/**', 'evals/golden/**') }}
          restore-keys: llm-cache-
      - run: dotnet tool restore
      - run: dotnet test src/UmbracoRag.Evals --filter "Category=Regression" --logger trx
      - run: dotnet run --project tools/EvalGate -- --baseline evals/baseline.json --results evals/results --out gate.md
      - run: dotnet tool run aieval report --path evals/results --output evals/report.html
        if: always()
      - uses: actions/upload-artifact@v4
        if: always()
        with: { name: eval-report, path: "evals/report.html" }
      - uses: marocchino/sticky-pull-request-comment@v2   # ⚠️ или gh pr comment
        if: always() && github.event_name == 'pull_request'
        with: { path: gate.md }
```

Bitbucket Pipelines (агентство на Bitbucket — тот же шаг):

```yaml
image: mcr.microsoft.com/dotnet/sdk:10.0
definitions:
  caches:
    llmcache: evals/results/cache
  steps:
    - step: &evals
        name: LLM evals gate
        caches: [dotnetcore, llmcache]
        script:
          - export EVAL_EXECUTION=$BITBUCKET_BUILD_NUMBER
          - dotnet tool restore
          - dotnet test src/UmbracoRag.Evals --filter "Category=Regression"
          - dotnet run --project tools/EvalGate -- --baseline evals/baseline.json --results evals/results --out gate.md
        after-script:
          - dotnet tool run aieval report --path evals/results --output evals/report.html || true
        artifacts: [evals/report.html, gate.md]
pipelines:
  pull-requests:
    "**":
      - step:
          <<: *evals
          condition:
            changesets:
              includePaths: ["prompts/**", "src/UmbracoRag.Core/**", "evals/**"]
  custom:
    nightly-evals:
      - step: *evals          # запуск по расписанию из UI Bitbucket (Schedules)
```

`ANTHROPIC_API_KEY` — secured repository variable. Обновление `baseline.json` — только из nightly на `main` (коммит ботом или артефакт в S3), никогда из PR.

## Грабли

> [!warning] Гейт «упал хоть один кейс»
> При 150 недетерминированных кейсах всегда что-то колеблется; команда начнёт игнорировать красный гейт или нажимать re-run до зелёного. Инварианты — строго, агрегаты — с допуском и статистикой.

> [!warning] Baseline обновляется из PR
> Если PR может переписать baseline, регрессия «легализуется» одним коммитом. Baseline — только из main/nightly.

> [!warning] Секреты в PR из форков
> Evals с ключом API на недоверенном коде — утечка ключа. Дорогие уровни — только для веток репозитория.

> [!warning] Кэш маскирует изменение
> Изменил пост-обработку, а кэш LLM-ответов вернул старое — метрики «не изменились». Ключ кэша CI включает хэш промптов, golden set и кода Core; при сомнении — прогон без кэша.

> [!warning] Изменился golden set в том же PR
> Сравнение с baseline на другой версии набора некорректно. Гейт считает метрики только по общим кейсам, новые кейсы — отдельной секцией «новые: N, pass rate X».

## 💡 Архитектор-угол

Гейт превращает «промпт-инжиниринг» в обычный инженерный процесс с Definition of Done. Для команды агентства это значит: любой разработчик может безопасно править промпты клиентского бота, ревьюер смотрит отчёт, а не перечитывает 40 ответов. Тот же механизм — для AI-ревью в PR: seeded-defect PR — это и есть golden set для ревьюера, а метрика «пойманные дефекты / ложные срабатывания» — его гейт. В оценке: CI-гейт с L1/L2/L3 ≈ 2–3 дня настройки + бюджет токенов в месяц, который ты заранее считаешь по usage.

## Самопроверка

> [!question]- Почему baseline обновляется только из main?
> Иначе PR может «узаконить» собственную регрессию, переписав эталонные метрики. Baseline — свойство принятой версии продукта.

> [!question]- Что делает McNemar-подход в гейте?
> Сравнивает только несогласные кейсы (pass→fail vs fail→pass) на одном наборе; если поломок значимо больше, чем починок, — регрессия. Это устойчивее к шуму, чем сравнение средних.

> [!question]- Как снизить стоимость CI-evals?
> Path filters, уровни (deterministic на каждый PR, судьи — по изменению промптов/RAG), кэш ответов LLM, Message Batches для nightly, prompt caching, бюджет прогона.

> [!question]- Что делать с флаки-кейсами?
> Выявлять повторными прогонами (k = 3 в nightly), помечать и не блокировать ими merge, но показывать; затем чинить причину (неоднозначный эталон/рубрика, нестабильный retrieval).

> [!question]- Чем hard invariant отличается от метрики с tolerance?
> Инвариант (безопасность, формат) должен держаться в 100% кейсов — любой провал блокирует. Метрика качества допускает небольшое падение в пределах шума.

## Задание

- [ ] Разделить тесты на `Category=Smoke|Regression|Capability`, реализовать `EVAL_LEVEL` (L1/L2/L3).
- [ ] Написать `tools/EvalGate` (сравнение с baseline, McNemar, markdown-вывод «стали падать / починились»).
- [ ] Настроить workflow GitHub Actions **или** Bitbucket Pipelines с path filters, кэшем LLM и отчётом в артефакт/комментарий.
- [ ] Сделать два PR: один, ухудшающий промпт (убрать правило цитирования) — гейт должен покраснеть; второй, правящий README — evals не должны запуститься.
- [ ] Посчитать стоимость L2 и L3 по usage и записать месячный бюджет evals в README.
