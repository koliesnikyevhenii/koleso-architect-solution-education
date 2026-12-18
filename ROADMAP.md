# Roadmap: Senior .NET → Solution Architect + AI

Программа рассчитана на ≈1 420 ч в основной линии. При темпе 10–12 ч в неделю это около 3 лет: 12 кварталов, в каждом 12 учебных недель и 1 буферная. Отдельно есть опциональный трек **Edge AI / IoT** (≈280 ч, нужно железо).

> [!tip] Ритм
> Пн–Пт по 1–1,5 ч (теория + код), Сб 3 ч (проект или артефакт), Вс 30 мин (ретро и галочки). Буферная неделя в конце квартала: догнать, повторить, закрыть артефакт.

## Модули

| Модуль | Часы | Артефакт для портфолио |
|---|---:|---|
| M0 Agentic SDLC и AI на работе | 37.5 | командный набор skills и правил для AI-агента |
| M1 Архитектурные основы | 94 | arc42-lite + C4 + 5 ADR по реальной системе |
| M2 Распределённые системы и resilience | 196 | публичный pet project: outbox, saga, chaos, SLO |
| M3 Архитектура данных | 94 | data design doc (isolation, partitioning, CDC → vector) |
| M4 AI engineering core | 289 | RAG-сервис + eval-отчёт + cost-дашборд |
| M5 Агенты и MCP | 152 | MCP-сервер с OAuth (Keycloak) + агент с evals |
| M6 Облако и платформа | 138 | pet project на AWS (Terraform + OIDC), Well-Architected review |
| M7 Безопасность и governance | 75 | STRIDE-модель, red-team отчёт, AI-use policy |
| M8 AI-архитектура и enterprise | 155 | 3 AI design docs с моделью стоимости |
| M10 Глубина .NET и фронтенд | 106.5 | разбор performance-инцидента, UI Control Center |
| M11 Карьера и портфолио | 82 | портфолио, доклад, 6 mock-интервью |
| *M9 Edge AI / IoT (опционально)* | *≈280* | *робот + Edge AI Capstone* |

### M0 — Agentic SDLC
- [[Claude Code и Agentic SDLC — курс/00 — Оглавление|Claude Code и Agentic SDLC]] — 24 ч
- [[Claude в Slack — курс/00 — Оглавление|Claude в Slack]] — 5.5 ч · [[Claude for Excel — курс/00 — Оглавление|Claude for Excel]] — 2 ч · [[herdr и Orca — курс/00 — Оглавление|herdr и Orca]] — 6 ч (skim)

### M1 — Архитектурные основы
- [[Архитектурное мышление и System Design — курс/00 — Оглавление|System Design]] — 36 ч · [[DDD и модульный монолит — курс/00 — Оглавление|DDD и модульный монолит]] — 30 ч
- [[How to learn microservices]] (книги) — 24 ч · [[dotnet-performance-tips-1m-users]] — 1 ч · [[Rest Api]] — 3 ч

### M2 — Распределённые системы
- [[Distributed Systems Resilience — курс/00 — Оглавление|Distributed Systems Resilience]] — 40 ч (**первым**) → [[Resilient HTTP Communication в .NET — курс/00 — Оглавление|Resilient HTTP]] — 14 ч (skim)
- Паттерны: [[Transactional Outbox]], [[Idempotency]], [[At-Least-Once Delivery]], [[Saga Pattern]], [[Distributed Locks]], [[Durable Execution]], [[Job Orchestration]], [[Observability]] — 16 ч
- [[RabbitMQ — basic]] — 5 ч · [[Event-Driven Architecture и брокеры — курс/00 — Оглавление|EDA и брокеры]] — 30 ч · [[pet project How to learn microservices|pet project]] — 40 ч
- [[Caching — Dashboard|Caching]] — 30 ч · [[Redis — обучающий гайд|Redis]] — 5 ч · [[gRPC и SignalR — курс/00 — Оглавление|gRPC и SignalR]] — 15 ч

### M3 — Данные
- [[Архитектура данных — курс/00 — Оглавление|Архитектура данных]] — 24 ч · [[Computer-Science-Internals]] — 40 ч · [[PostgreSQL для .NET]] — 6 ч · [[Elasticsearch — обучающий гайд|Elasticsearch]] — 14 ч · [[High-Performance Data Processing в .NET — курс/00 — Оглавление|HPDP]] — 10 ч

### M4 — AI engineering
- [[AI Education Plan]]: [[Этап 0 — Фундамент]] — 38 ч · [[Этап 1 — AI Developer (.NET)]] — 70 ч · [[Этап 2 — RAG Engineer]] — 83 ч
- [[Трек — Amazon Bedrock (.NET Solution Architect)|Amazon Bedrock]] — 50 ч · [[Трек — Local LLM (Ollama & LM Studio)|Local LLM]] — 30 ч · [[Evals и LLMOps — курс/00 — Оглавление|Evals и LLMOps]] — 26 ч

### M5 — Агенты и MCP
- [[Этап 3 — MCP-трек (.NET Lead)]] — 38 ч · [[Этап 3B — AI Agents]] — 81 ч · [[n8n и Workflow Orchestration — курс/00 — Оглавление|n8n]] — 28 ч
- [[Windows Auth и Kerberos — курс/00 — Оглавление|Windows Auth и Kerberos]]: уроки 06–08 и 10 (OAuth 2.1, BFF, DPoP, MCP auth) — 9 ч

### M6 — Облако и платформа
- [[AWS для архитектора (SAA) — курс/00 — Оглавление|AWS (SAA)]] — 56 ч · [[Azure для архитектора — курс/00 — Оглавление|Azure]] — 16 ч · [[CI-CD, Platform Engineering и SRE — курс/00 — Оглавление|CI/CD и SRE]] — 24 ч
- [[Kubernetes — обучающий гайд|Kubernetes]] — 20 ч · [[Terraform — обучающий гайд|Terraform]] — 14 ч · Container Internals & Podman — 8 ч (skim)

### M7 — Безопасность
- [[Security Architecture — курс/00 — Оглавление|Security Architecture]] — 24 ч · [[Этап 5 — AI Security]] — 44 ч · [[Tor и даркнет — курс/00 — Оглавление|Tor]] — 7 ч

### M8 — AI-архитектура
- [[Этап 4 — AI Architecture]] — 71 ч · [[Этап 6 — Enterprise AI]] — 72 ч · [[Миграции и модернизация — курс/00 — Оглавление|Миграции и модернизация]] — 12 ч

### M10 — Глубина .NET и фронтенд
- [[Modern .NET Internals — .NET 11/00 — Dashboard|Modern .NET Internals]] — путь архитектора «must know» 45 ч из ≈163 (CLR, Memory, JIT, GC, Threading, Async, Performance)
- Метапрограммирование — 4 ч · JSONPath — 2 ч · [[00 - Dashboard|Modern UI (Nuxt, Tailwind, shadcn-vue)]] — 40 ч · [[MobX — обучающий гайд|MobX]] — 7.5 ч · [[Pinia — обучающий гайд|Pinia]] — 8 ч

### M11 — Карьера
- [[Этап 7 — Solution Architect]] — 40 ч · [[00 — Interview bank index|Банк интервью архитектора]] — 20 ч · портфолио (блог, доклад, CV) — 20 ч

### M9 — Edge AI / IoT (опционально)
[[ESP32 — детальный гайд основы|ESP32 основы]] → [[ESP32 - продвинутый гайд|ESP32 продвинутый]] (MQTT → RabbitMQ → .NET, робот, камера, автопилот, CV) → Arduino / Sensor Kit → [[Raspberry Pi — детальный гайд основы|Raspberry Pi]] → [[GROUND Robotic Complex|GROUND]] → [[Edge AI Capstone — Robot Fleet Platform — курс/00 — Оглавление|Edge AI Capstone]] (72 ч). Живой пример проекта: [arduinoEducation](https://github.com/koliesnikyevhenii/arduinoEducation), [esp32-lessons](https://github.com/koliesnikyevhenii/esp32-lessons). Трек можно вести параллельно (+3 ч/нед) или отдельным блоком.

## Календарь (кварталы от твоего старта)

| Квартал | Основная линия | Боковая | Веха |
|---|---|---|---|
| 1 | M0, System Design, DDD, книги | — | пакет ADR/C4 |
| 2 | Этап 0, Этап 1 | Internals: CLR + Memory | первая AI-фича на .NET |
| 3 | DSR, Resilient HTTP, паттерны, RabbitMQ, EDA, gRPC | Internals: JIT | репозиторий resilience-лаб |
| 4 | Этап 2, Bedrock | — | RAG-сервис · AWS AIF-C01 |
| 5 | pet project, Caching, Redis, PostgreSQL, Данные, ES | Internals: GC | pet project v1 публично |
| 6 | Этап 3 (MCP), Keycloak/OAuth, Evals, Local LLM | книги | MCP-сервер + eval-отчёт |
| 7 | AWS, K8s, Terraform, CI/CD + SRE, CS | — | AWS SAA |
| 8 | Этап 3B, n8n | Internals: Threading + Async; Pinia | production-grade агент |
| 9 | Security, Этап 5, Tor, Azure, HPDP | — | threat model · Azure AI-103 |
| 10 | Этап 4, Этап 6 (часть), Internals: Performance | MobX | 3 AI design docs |
| 11 | Этап 6, Миграции, Modern UI | — | UI Control Center |
| 12 | Этап 7, интервью, портфолио | — | портфолио · mock-интервью |

> [!warning] Коды экзаменов меняются
> Перед записью проверь актуальный код на сайте вендора (например, AI-102 заменён на AI-103, у SAA возможна ревизия C04).

## Дальше (после программы)
Остаток Modern .NET Internals (≈118 ч), Computer Science Internals полностью, Kerberos 01–05, полные версии курсов, которые в плане идут в режиме skim, Raspberry Pi продвинутый (SkyPi), GSM SIM800L, UGV Rover.

## 📊 Прогресс (live)

> [!info] Считается само: нужен плагин Dataview
> Obsidian → Settings → Community plugins → Browse → **Dataview** → Install → Enable, затем в настройках Dataview включи **Enable JavaScript Queries**. После этого здесь появятся проценты по модулям и курсам (вес курса = его часы). Отметил галочку в курсе — открыл эту заметку — всё пересчитано. На GitHub блок виден как код — это нормально.

```dataviewjs
const ITEMS = [["M0", "Claude Code и Agentic SDLC", "04 AI/Tools/Claude Code и Agentic SDLC — курс/00 — Оглавление.md", "section:Прогресс", 24.0], ["M0", "Claude в Slack", "04 AI/Tools/Claude в Slack — курс/00 — Оглавление.md", "section:Прогресс", 5.5], ["M0", "Claude for Excel", "04 AI/Tools/Claude for Excel — курс/00 — Оглавление.md", "section:Прогресс", 2.0], ["M0", "herdr и Orca", "04 AI/Tools/herdr и Orca — курс/00 — Оглавление.md", "section:Прогресс", 6.0], ["M1", "System Design", "01 Architecture/Архитектурное мышление и System Design — курс/00 — Оглавление.md", "section:Прогресс", 36.0], ["M1", "DDD и модульный монолит", "01 Architecture/DDD и модульный монолит — курс/00 — Оглавление.md", "section:Прогресс", 30.0], ["M2", "Distributed Systems Resilience", "02 Distributed Systems/microservices architecture/Distributed Systems Resilience — курс/00 — Оглавление.md", "section:Прогресс", 40.0], ["M2", "Resilient HTTP", "02 Distributed Systems/Resilient HTTP Communication в .NET — курс/00 — Оглавление.md", "section:Прогресс", 14.0], ["M2", "EDA и брокеры", "02 Distributed Systems/Event-Driven Architecture и брокеры — курс/00 — Оглавление.md", "section:Прогресс", 30.0], ["M2", "gRPC и SignalR", "02 Distributed Systems/gRPC и SignalR — курс/00 — Оглавление.md", "section:Прогресс", 15.0], ["M2", "pet project", "02 Distributed Systems/microservices architecture/pet project How to learn microservices.md", "all", 40.0], ["M3", "Архитектура данных", "03 Data/Архитектура данных — курс/00 — Оглавление.md", "section:Прогресс", 24.0], ["M3", "HPDP", "03 Data/High-Performance Data Processing в .NET — курс/00 — Оглавление.md", "section:Прогресс", 10.0], ["M4", "Этап 0", "04 AI/education/Этапы/Этап 0 — Фундамент.md", "success", 38.0], ["M4", "Этап 1", "04 AI/education/Этапы/Этап 1 — AI Developer (.NET).md", "success", 70.0], ["M4", "Этап 2", "04 AI/education/Этапы/Этап 2 — RAG Engineer.md", "success", 83.0], ["M4", "Bedrock", "04 AI/education/Этапы/Трек — Amazon Bedrock (.NET Solution Architect).md", "success", 50.0], ["M4", "Local LLM", "04 AI/education/Этапы/Трек — Local LLM (Ollama & LM Studio).md", "success", 30.0], ["M4", "Evals и LLMOps", "04 AI/Evals и LLMOps — курс/00 — Оглавление.md", "section:Прогресс", 26.0], ["M5", "Этап 3 MCP", "04 AI/education/Этапы/Этап 3 — MCP-трек (.NET Lead).md", "success", 38.0], ["M5", "Этап 3B Agents", "04 AI/education/Этапы/Этап 3B — AI Agents.md", "success", 81.0], ["M5", "n8n", "04 AI/n8n и Workflow Orchestration — курс/00 — Оглавление.md", "section:Прогресс", 28.0], ["M5", "Kerberos/OAuth", "06 Security/Windows Auth и Kerberos — курс/00 — Оглавление.md", "section:Прогресс", 9.0], ["M6", "AWS (SAA)", "05 Cloud & Platform/AWS для архитектора (SAA) — курс/00 — Оглавление.md", "section:Прогресс", 56.0], ["M6", "Azure", "05 Cloud & Platform/Azure для архитектора — курс/00 — Оглавление.md", "section:Прогресс", 16.0], ["M6", "CI/CD и SRE", "05 Cloud & Platform/CI-CD, Platform Engineering и SRE — курс/00 — Оглавление.md", "section:Прогресс", 24.0], ["M7", "Security Architecture", "06 Security/Security Architecture — курс/00 — Оглавление.md", "section:Прогресс", 24.0], ["M7", "Этап 5", "04 AI/education/Этапы/Этап 5 — AI Security.md", "success", 44.0], ["M7", "Tor", "06 Security/Tor и даркнет — курс/00 — Оглавление.md", "section:Прогресс", 7.0], ["M8", "Этап 4", "04 AI/education/Этапы/Этап 4 — AI Architecture.md", "success", 71.0], ["M8", "Этап 6", "04 AI/education/Этапы/Этап 6 — Enterprise AI.md", "success", 72.0], ["M8", "Миграции", "01 Architecture/Миграции и модернизация — курс/00 — Оглавление.md", "section:Прогресс", 12.0], ["M9", "ESP32 основы", "09 Robotics & Edge AI/ESP32/ESP32 — детальный гайд основы.md", "all", 30.0], ["M9", "ESP32 продвинутый", "09 Robotics & Edge AI/ESP32/ESP32 - продвинутый гайд.md", "section:Прогресс по этапам", 100.0], ["M9", "Edge AI Capstone", "09 Robotics & Edge AI/Edge AI Capstone — Robot Fleet Platform — курс/00 — Оглавление.md", "section:Прогресс", 72.0], ["M10", "Modern .NET Internals", "07 .NET Depth/Modern .NET Internals — .NET 11", "status", 45.0], ["M10", "Modern UI (Nuxt)", "08 Frontend/Modern UI Architecture - Nuxt Tailwind shadcn-vue/00 - Dashboard.md", "all", 40.0], ["M10", "Метапрограммирование", "07 .NET Depth/Метапрограммирование и Zero-Allocation в .NET — курс/00 — Оглавление.md", "section:Прогресс", 4.0], ["M11", "Этап 7", "04 AI/education/Этапы/Этап 7 — Solution Architect.md", "success", 40.0]];
const NAMES = {M0:"Agentic SDLC",M1:"Архитектурные основы",M2:"Распределённые системы",M3:"Данные",M4:"AI engineering",M5:"Агенты и MCP",M6:"Облако",M7:"Безопасность",M8:"AI-архитектура",M9:"Edge AI / IoT",M10:"Глубина .NET и фронтенд",M11:"Карьера"};
const CB = /^\s*(?:>\s*)*[-*+] \[( |x|X)\]/;
function scoped(text, scope) {
  const lines = text.split("\n");
  if (scope === "all") return lines;
  if (scope === "success") { const out=[]; let inside=false;
    for (const l of lines) { if (/^>\s*\[!success\]/.test(l)) { inside=true; continue; }
      if (inside && !l.startsWith(">")) inside=false; if (inside) out.push(l); } return out; }
  if (scope.startsWith("section:")) { let [name, flt] = scope.slice(8).split("|"); name=name.toLowerCase();
    let out=null, lvl=0;
    for (const l of lines) { const h=l.match(/^(#{1,6})\s+(.*)/);
      if (h && out===null && h[2].toLowerCase().includes(name)) { out=[]; lvl=h[1].length; continue; }
      if (h && out!==null && h[1].length<=lvl) break;
      if (out!==null && (!flt || new RegExp(flt).test(l))) out.push(l); }
    return out || []; }
  return lines;
}
async function ratio(path, scope) {
  if (scope === "status") {
    const topics = dv.pages(`"${path}"`).where(p => p.file.folder.endsWith("/Topics"));
    const done = topics.where(p => ["done","completed"].includes(String(p.status))).length;
    return [topics.length ? done/topics.length : 0, `${done}/${topics.length} тем`];
  }
  const text = await dv.io.load(path);
  if (text === undefined) return [null, "файл не найден"];
  let d=0, t=0; for (const l of scoped(text, scope)) { const m=l.match(CB); if (m) { t++; if (m[1] !== " ") d++; } }
  return [t ? d/t : 0, `${d}/${t}`];
}
const bar = r => `<progress value="${Math.round(r*100)}" max="100" style="width:120px"></progress> ${Math.round(r*100)}%`;
const mods = {}, rows = [];
for (const [m, label, path, scope, h] of ITEMS) {
  const [r, info] = await ratio(path, scope);
  rows.push([m, dv.fileLink(path.replace(/\.md$/,""), false, label), r===null ? "—" : bar(r), info]);
  mods[m] ??= [0,0]; mods[m][0] += h*(r||0); mods[m][1] += h;
}
const done = Object.values(mods).reduce((a,v)=>a+v[0],0), total = Object.values(mods).reduce((a,v)=>a+v[1],0);
dv.paragraph(`**Всего: ${Math.round(done)} из ${Math.round(total)} ч · ${bar(done/total)}**`);
dv.table(["Модуль","Прогресс","Часы"], Object.keys(mods).sort((a,b)=>+a.slice(1)-+b.slice(1))
  .map(k => [`${k} ${NAMES[k]}`, bar(mods[k][0]/mods[k][1]), `${Math.round(mods[k][0])}/${mods[k][1]}`]));
dv.header(4, "По курсам");
dv.table(["Модуль","Курс","Прогресс","Галочки"], rows);
```

## Как отмечать прогресс

1. **Форкни репозиторий** и открой папку как vault в [Obsidian](https://obsidian.md). Можно и без Obsidian, прямо в GitHub или в любом редакторе Markdown.
2. **Отмечай галочки** `- [ ]` → `- [x]`:
   - в курсе — раздел `## Прогресс` в `00 — Оглавление`;
   - в этапах AI-плана — чек-листы `> [!success]` в конце недели или этапа;
   - в Modern .NET Internals — `status: not-started` → `status: done` в заметке темы;
   - кварталы и сертификаты — в таблице ниже.
3. **Коммить раз в неделю** (`git commit -m "week 12"`). История коммитов в форке — это твой дневник обучения, и GitHub показывает, сколько галочек отмечено.
4. **Проценты по модулям**: блок «📊 Прогресс (live)» выше (Dataview) или без Obsidian — `python tools/progress.py` (Python 3.10+).
5. **Обновления курсов**: `git remote add upstream https://github.com/koliesnikyevhenii/koleso-architect-solution-education` и время от времени `git pull upstream main`. Галочки живут в твоих файлах, поэтому при конфликте оставляй свои отметки.

## Мой прогресс
- [ ] Квартал 1 · [ ] 2 · [ ] 3 · [ ] 4 · [ ] 5 · [ ] 6 · [ ] 7 · [ ] 8 · [ ] 9 · [ ] 10 · [ ] 11 · [ ] 12
- [ ] AWS AIF-C01 · [ ] AWS SAA · [ ] Azure AI-103 · [ ] AWS GenAI Pro (опц.)
