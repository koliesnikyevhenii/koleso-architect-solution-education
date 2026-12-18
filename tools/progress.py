"""Прогресс по ROADMAP.md: считает галочки в курсах и проценты по модулям (взвешено часами).

Counts checkboxes in each plan item, weights by the item's plan hours, aggregates per module M0-M11,
compares with the quarter calendar and prints a Markdown report (+ JSON with --json).

Scopes:
  section:<Heading>[|regex]  checkboxes under the first heading containing <Heading> (until next heading of same/higher level)
  success            checkboxes inside `> [!success]` callouts
  all                every checkbox in the file
  status             Internals: share of Topics/*.md with `status: done` (or completed) in frontmatter
  done               item is already complete (counted as 100%)

Usage: python learning_progress.py [--vault PATH] [--json OUT.json] [--today YYYY-MM-DD]
"""
import argparse, datetime as dt, glob, json, os, re

ML = "."
# (module, label, path relative to vault, scope, plan hours)
ITEMS = [
 ("M0","Claude Code и Agentic SDLC",f"{ML}/04 AI/Tools/Claude Code и Agentic SDLC — курс/00 — Оглавление.md","section:Прогресс",24),
 ("M0","Claude в Slack",f"{ML}/04 AI/Tools/Claude в Slack — курс/00 — Оглавление.md","section:Прогресс",5.5),
 ("M0","Claude for Excel",f"{ML}/04 AI/Tools/Claude for Excel — курс/00 — Оглавление.md","section:Прогресс",2),
 ("M0","herdr и Orca",f"{ML}/04 AI/Tools/herdr и Orca — курс/00 — Оглавление.md","section:Прогресс",6),
 ("M1","System Design",f"{ML}/01 Architecture/Архитектурное мышление и System Design — курс/00 — Оглавление.md","section:Прогресс",36),
 ("M1","DDD и модульный монолит",f"{ML}/01 Architecture/DDD и модульный монолит — курс/00 — Оглавление.md","section:Прогресс",30),
 ("M2","Distributed Systems Resilience",f"{ML}/02 Distributed Systems/microservices architecture/Distributed Systems Resilience — курс/00 — Оглавление.md","section:Прогресс",40),
 ("M2","Resilient HTTP",f"{ML}/02 Distributed Systems/Resilient HTTP Communication в .NET — курс/00 — Оглавление.md","section:Прогресс",14),
 ("M2","EDA и брокеры",f"{ML}/02 Distributed Systems/Event-Driven Architecture и брокеры — курс/00 — Оглавление.md","section:Прогресс",30),
 ("M2","gRPC и SignalR",f"{ML}/02 Distributed Systems/gRPC и SignalR — курс/00 — Оглавление.md","section:Прогресс",15),
 ("M2","pet project",f"{ML}/02 Distributed Systems/microservices architecture/pet project How to learn microservices.md","all",40),
 ("M3","Архитектура данных",f"{ML}/03 Data/Архитектура данных — курс/00 — Оглавление.md","section:Прогресс",24),
 ("M3","HPDP",f"{ML}/03 Data/High-Performance Data Processing в .NET — курс/00 — Оглавление.md","section:Прогресс",10),
 ("M4","Этап 0",f"{ML}/04 AI/education/Этапы/Этап 0 — Фундамент.md","success",38),
 ("M4","Этап 1",f"{ML}/04 AI/education/Этапы/Этап 1 — AI Developer (.NET).md","success",70),
 ("M4","Этап 2",f"{ML}/04 AI/education/Этапы/Этап 2 — RAG Engineer.md","success",83),
 ("M4","Bedrock",f"{ML}/04 AI/education/Этапы/Трек — Amazon Bedrock (.NET Solution Architect).md","success",50),
 ("M4","Local LLM",f"{ML}/04 AI/education/Этапы/Трек — Local LLM (Ollama & LM Studio).md","success",30),
 ("M4","Evals и LLMOps",f"{ML}/04 AI/Evals и LLMOps — курс/00 — Оглавление.md","section:Прогресс",26),
 ("M5","Этап 3 MCP",f"{ML}/04 AI/education/Этапы/Этап 3 — MCP-трек (.NET Lead).md","success",38),
 ("M5","Этап 3B Agents",f"{ML}/04 AI/education/Этапы/Этап 3B — AI Agents.md","success",81),
 ("M5","n8n",f"{ML}/04 AI/n8n и Workflow Orchestration — курс/00 — Оглавление.md","section:Прогресс",28),
 ("M5","Kerberos/OAuth",f"{ML}/06 Security/Windows Auth и Kerberos — курс/00 — Оглавление.md","section:Прогресс",9),
 ("M6","AWS (SAA)",f"{ML}/05 Cloud & Platform/AWS для архитектора (SAA) — курс/00 — Оглавление.md","section:Прогресс",56),
 ("M6","Azure",f"{ML}/05 Cloud & Platform/Azure для архитектора — курс/00 — Оглавление.md","section:Прогресс",16),
 ("M6","CI/CD и SRE",f"{ML}/05 Cloud & Platform/CI-CD, Platform Engineering и SRE — курс/00 — Оглавление.md","section:Прогресс",24),
 ("M7","Security Architecture",f"{ML}/06 Security/Security Architecture — курс/00 — Оглавление.md","section:Прогресс",24),
 ("M7","Этап 5",f"{ML}/04 AI/education/Этапы/Этап 5 — AI Security.md","success",44),
 ("M7","Tor",f"{ML}/06 Security/Tor и даркнет — курс/00 — Оглавление.md","section:Прогресс",7),
 ("M8","Этап 4",f"{ML}/04 AI/education/Этапы/Этап 4 — AI Architecture.md","success",71),
 ("M8","Этап 6",f"{ML}/04 AI/education/Этапы/Этап 6 — Enterprise AI.md","success",72),
 ("M8","Миграции",f"{ML}/01 Architecture/Миграции и модернизация — курс/00 — Оглавление.md","section:Прогресс",12),
 ("M9","ESP32 основы",f"{ML}/09 Robotics & Edge AI/ESP32/ESP32 — детальный гайд основы.md","all",30),
 ("M9","ESP32 продвинутый",f"{ML}/09 Robotics & Edge AI/ESP32/ESP32 - продвинутый гайд.md","section:Прогресс по этапам",100),
 ("M9","Edge AI Capstone",f"{ML}/09 Robotics & Edge AI/Edge AI Capstone — Robot Fleet Platform — курс/00 — Оглавление.md","section:Прогресс",72),
 ("M10","Modern .NET Internals",f"{ML}/07 .NET Depth/Modern .NET Internals — .NET 11","status",45),
 ("M10","Modern UI (Nuxt)",f"{ML}/08 Frontend/Modern UI Architecture - Nuxt Tailwind shadcn-vue/00 - Dashboard.md","all",40),
 ("M10","Метапрограммирование",f"{ML}/07 .NET Depth/Метапрограммирование и Zero-Allocation в .NET — курс/00 — Оглавление.md","section:Прогресс",4),
 ("M11","Этап 7",f"{ML}/04 AI/education/Этапы/Этап 7 — Solution Architect.md","success",40),
]

CB = re.compile(r"^\s*(?:>\s*)*[-*+] \[( |x|X)\]")
HEAD = re.compile(r"^(#{1,6})\s+(.*)")

def boxes(lines):
    done = total = 0
    for l in lines:
        m = CB.match(l)
        if m:
            total += 1; done += m.group(1) in "xX"
    return done, total

def scope_lines(text, scope):
    lines = text.splitlines()
    if scope == "all":
        return lines
    if scope == "success":
        out, inside = [], False
        for l in lines:
            if re.match(r"^>\s*\[!success\]", l): inside = True; continue
            if inside and not l.startswith(">"): inside = False
            if inside: out.append(l)
        return out
    if scope.startswith("section:"):
        name = scope.split(":", 1)[1]; flt = None
        if "|" in name: name, flt = name.split("|", 1)
        name = name.lower(); out = None; lvl = 0
        for l in lines:
            h = HEAD.match(l)
            if h and out is None and name in h.group(2).lower():
                out, lvl = [], len(h.group(1)); continue
            if h and out is not None and len(h.group(1)) <= lvl: break
            if out is not None and (flt is None or re.search(flt, l)): out.append(l)
        return out or []
    return lines

def item_ratio(vault, path, scope):
    full = os.path.join(vault, path)
    if scope == "done": return 1.0, "done"
    if scope == "status":
        files = glob.glob(os.path.join(full, "0[1-8]*", "Topics", "*.md"))
        d = sum(1 for f in files if re.search(r"^status:\s*(done|completed)", open(f, encoding="utf-8").read(), re.M))
        return (d / len(files) if files else 0.0), f"{d}/{len(files)} тем"
    if not os.path.exists(full): return None, "файл не найден"
    d, t = boxes(scope_lines(open(full, encoding="utf-8").read(), scope))
    return (d / t if t else 0.0), f"{d}/{t}"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--json"); ap.add_argument("--today")
    a = ap.parse_args()
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    mods = {}; rows = []
    for mod, label, path, scope, hrs in ITEMS:
        r, info = item_ratio(a.vault, path, scope)
        rows.append((mod, label, hrs, r, info))
        m = mods.setdefault(mod, [0.0, 0.0]); m[0] += hrs * (r or 0); m[1] += hrs
    done_h = sum(v[0] for v in mods.values()); tot_h = sum(v[1] for v in mods.values())
    print(f"# Прогресс на {today}\n")
    print(f"Отслеживаемые курсы: **{done_h:.0f} из {tot_h:.0f} ч ({done_h / tot_h:.0%})**.\n")
    print("| Модуль | Готово | Часы |\n|---|---:|---:|")
    for k in sorted(mods, key=lambda s: int(s[1:])):
        d, t = mods[k]; print(f"| {k} | {d / t:.0%} | {d:.0f}/{t:.0f} |")
    print("\n| Модуль | Курс | Прогресс | Галочки |\n|---|---|---:|---|")
    for mod, label, hrs, r, info in rows:
        print(f"| {mod} | {label} | {'—' if r is None else f'{r:.0%}'} | {info} |")
    if a.json:
        json.dump({"date": str(today), "modules": {k: round(100 * v[0] / v[1]) for k, v in mods.items()}},
                  open(a.json, "w", encoding="utf-8"), ensure_ascii=False)

if __name__ == "__main__":
    main()
