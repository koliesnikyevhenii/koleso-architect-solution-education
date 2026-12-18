[[00 — Оглавление|Оглавление]] · Предыдущий: [[02 — Возможности и сценарии]] · Следующий: [[04 — Проблематика и риски]]

# Урок 3 — Enterprise: развёртывание и контроль

> [!summary] Коротко
> Три решения архитектора: **(1) как раскатать** (M365 Admin Center через AppSource или custom manifest), **(2) куда идёт inference** (Claude account / Bedrock / Vertex / Foundry / LLM gateway — это определяет residency, фичи и биллинг), **(3) какие гайки закрутить** (`disabled_features`, `access_policies` по Purview-меткам, OTel, Compliance API).

## Цель

Уметь собрать для клиента схему внедрения и ответить на вопросы ИБ: «где данные», «как отключить», «как аудировать».

## Теория

### 1. Развёртывание

| Путь | Шаги |
|---|---|
| **Индивидуально** | AppSource → «Claude for Microsoft 365» → Get it now → активировать в Excel → логин в Claude |
| **Централизованно (Store разрешён)** | M365 Admin Center → Settings → Org Settings → User owned apps and services → «Let users access the Office Store»; затем Settings → **Integrated apps** → Add-ins → найти add-in → назначить на всю org / пользователей / группы |
| **Custom manifest** (Store закрыт или нужен 3P) | Integrated apps → Upload custom apps → Office Add-in → manifest (базовый: `pivot.claude.ai/manifest-excel.xml`). Появляется до **72 часов**, может понадобиться перезапуск Office |

- Каждое изменение manifest → **увеличивай `<Version>`**, иначе Office держит старый.
- Помощник: Claude Code-плагин `claude-for-msft-365-install` (repo `anthropics/financial-services`), wizard `/claude-for-msft-365-install:setup`; команды manifest, consent, update-user-attrs, bootstrap, debug, export-data.
- Entra-приложение Anthropic: **«Claude for Office»**, publisher Anthropic PBC (verified).

> [!warning] Known issue: Entra PIM
> Integrated apps не видит роли, активированные через Privileged Identity Management → deployment падает (Microsoft ID 11126536). Обход — развернуть из аккаунта с **постоянно активной** ролью.

### 2. Inference path

```mermaid
flowchart TB
    ADD[Add-in] --> A{Путь}
    A -->|по умолчанию| ANT[Claude account<br/>Anthropic API]
    A --> GW[LLM gateway<br/>LiteLLM / Portkey / Kong…]
    A --> BR[Bedrock direct<br/>Entra → IAM OIDC → role]
    A --> VX[Vertex AI direct<br/>Google OAuth]
    A --> FD[Foundry direct<br/>API key или Entra keyless]
    GW --> ANT & BR & VX & FD
```

| Путь | Auth | Особенности |
|---|---|---|
| **Claude account** | Логин Claude (SSO организации) | Все фичи, включая cross-app, M365 connector |
| **LLM gateway** | `x-api-key` (default) или `Authorization: Bearer`; токен через bootstrap | `gateway_api_format`: `anthropic` (нужны `POST /v1/messages`, `GET /v1/models`) / `bedrock` / `vertex`. Gateway обязан пробрасывать `anthropic-version` и отдавать **CORS для `https://pivot.claude.ai`** на всех ответах, включая ошибки |
| **Bedrock direct** | Entra ID token → IAM OIDC → AWS role (`bedrock:InvokeModel`, `…WithResponseStream`) | **Нет GovCloud**; нет web search и code execution |
| **Vertex direct** | Google OAuth client | Web search есть, code execution нет |
| **Foundry direct** | API key или keyless Entra (`gateway_auth_source=entra`, scope `https://cognitiveservices.azure.com/.default`, роль Cognitive Services User) | Deployment names = дефолтные model ID (`claude-opus-5-5`…); code execution только на Anthropic-hosted deployment |

Общее для всех 3P: **нет cross-app, dictation, icon search в PowerPoint**, нет M365 connector; connectors — только remote MCP, настроенные админом; загруженные файлы недоступны code execution.

> [!danger] Безопасность gateway
> - Токен, введённый вручную, хранится в **localStorage** sandbox-iframe, не в keychain и **не обновляется сам** → используй bootstrap endpoint (обновляет за ~5 мин до истечения).
> - Только gateway-токены, **никогда** сырые облачные креды. Секреты — не в Entra extension attributes и не в query string manifest (после `#`; с 19.10.2026 креды в query string игнорируются).
> - LiteLLM: pin по точной версии/digest. Версии PyPI **1.82.7, 1.82.8, 1.107.0** содержали credential-stealer; 21.10.2026 часть Docker-тегов (`latest`, `main-latest`, `main-stable`, `v1.107.0`) указывала на скомпрометированный образ. Virtual key на пользователя, не proxy-admin; ограничь пути (prefix `/v1/messages` открывает и `/v1/messages/batches`).

### 3. Контроли

| Контроль | Что делает |
|---|---|
| **`disabled_features`** | Выключить на org: `addin.access` (kill switch), `file.upload`, `web_search`, `code_execution`, `skills.authoring`, `thumbs`, `permission_mode.accept_all_edits`, `permission_mode.dangerously_always_allow`, `mail.delete`, `auto_open.default_on`. Неизвестные slug игнорируются — **опечатка = молча не работает** |
| **`access_policies`** | Политики по документам; метки по `mip_label_guid`, не по имени |
| **Purview sensitivity labels** (Enterprise) | Заблокированная метка → книга не читается, вложения не загружаются; нечитаемая метка тоже блокирует |
| **OpenTelemetry** | Свой collector получает session ID, tool inputs/outputs, **текст промптов**, ссылки на документы → это чувствительное хранилище. Нужен CORS для `pivot.claude.ai`; managed OTLP (напр. Grafana Cloud) обычно падает на preflight — ставь свой collector |
| **Compliance API** (Enterprise) | Сессии Excel включены |
| **Analytics** | Claude Enterprise Analytics API; CSV в admin console; для 3P — биллинг облака и логи gateway |
| **Skills через bootstrap** | До 200 skills, загрузка 15 с/skill, до 20 параллельно, bootstrap-вызов 10 с; ставь `sha256`, чтобы не качать заново |

> [!warning] Enterprise ≠ всё как в claude.ai
> Кастомный **retention организации не наследуется**, активность add-in **не попадает** в Enterprise audit logs и data exports (только через Compliance API). Для ZDR-требований — смотри 3P-путь. ⚠️ Сторонние обзоры пишут, что ZDR для add-in не поддерживается — сверяй с Trust Center.

### Сетевой allowlist (минимум)

`pivot.claude.ai`, `claude.ai/api/`, `bridge.claudeusercontent.com` (cross-app; при IP-allowlist должен выходить через разрешённый адрес, иначе тихо отваливается только cross-app), плюс эндпоинты gateway/облака и MCP-серверов.

## Практика (на бумаге)

Нарисуй для клиента «финтех, AWS-first, Entra ID, данные не должны уходить из AWS»:
1. Inference path → Bedrock direct (или gateway в AWS). Что теряем? (web search, code execution, cross-app.)
2. Набор `disabled_features` (например `file.upload`, `permission_mode.dangerously_always_allow`, `skills.authoring`).
3. Метки Purview «Highly Confidential» → блок через `access_policies`.
4. Где живёт OTel collector и кто имеет к нему доступ.

## 💡 Архитектор-угол

- Решение «Claude account vs 3P» — это компромисс **фичи ↔ контроль данных**. Зафиксируй в ADR, с таблицей потерянных фич.
- Kill switch `addin.access` — твой план отката. Упомяни его в runbook.
- OTel-хранилище с промптами классифицируй как минимум так же, как сами книги.

## Самопроверка

> [!question]- Что надо сделать после изменения manifest, чтобы Office его подхватил?
> Увеличить `<Version>`; ждать до 72 ч / перезапустить Office.

> [!question]- Что гарантированно пропадает на любом third-party path?
> Work across apps, dictation, icon search в PowerPoint, M365 connector.

> [!question]- Почему `disabled_features` опасен опечатками?
> Неизвестные slug молча игнорируются — фича остаётся включённой.

> [!question]- Какое требование к gateway чаще всего забывают?
> CORS-заголовки для `https://pivot.claude.ai` на всех ответах, включая ошибки (и проброс `anthropic-version`).

> [!question]- Попадёт ли активность add-in в Enterprise audit logs?
> Нет; только Compliance API (и OTel, если настроен).
