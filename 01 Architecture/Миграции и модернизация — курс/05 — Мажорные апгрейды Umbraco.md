[[04 — .NET Framework → .NET|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Миграции БД без простоя]]

# Урок 5 — Мажорные апгрейды Umbraco

> [!summary] Коротко
> Путь **v8 → v17 LTS** — это не «обновить NuGet». Это три разных по природе перехода: **v8 → v10/13** — смена платформы (.NET Framework → ASP.NET Core), переносится только БД с контентом, весь код и шаблоны переписываются; **v13 → v14+** — новый backoffice **Bellissima** (Web Components/Lit вместо AngularJS), удалены Nested Content, Grid Layout, macros, legacy Media Picker; **v14 → v17** — новый формат данных block editors (контент-миграция в v15), удаление NuCache-снапшотов (v15), TinyMCE (v16), UTC-даты (v17). Архитектор планирует его как программу из нескольких релизов с отдельными рисками на каждом шаге.

## Цель

Уметь спланировать апгрейд реального Umbraco-проекта до v17 LTS: выбрать путь и промежуточные остановки, инвентаризировать breaking changes, подготовить контент (Nested Content → Block List, Grid → Block Grid), спланировать долгую контент-миграцию, синхронизировать окружения через uSync и оценить объём работ.

## Термины

- **LTS / STS** — Long-term (3 года: 2 активной поддержки + 1 security) / Short-term (~1.5 года) релизы. LTS: v10, v13, v17. Следующий LTS по ритму — v21 ⚠️.
- **Content migration** — переиспользование БД старой версии новой установкой: схема и данные мигрируют при первом запуске.
- **Unattended upgrade** — миграции запускаются без мастера: `Umbraco:CMS:Unattended:UpgradeUnattended = true`.
- **Bellissima** — новый backoffice (v14+), Web Components + Lit + Umbraco UI Library, расширения через `umbraco-package.json` и манифесты.
- **Management API** — REST API backoffice v14+ (заменил `/umbraco/backoffice/api`-контроллеры).
- **Block List / Block Grid** — современные block editors; замена Nested Content и Grid Layout.
- **uSync** — сериализация схемы (doc types, data types, templates, dictionary…) в файлы `uSync/v9/*.config` и импорт между окружениями.
- **uSync.Migrations** — community-пакет Jumoo для конвертации данных v7/v8 (в т.ч. Nested Content → Block List, Grid → Block Grid) ⚠️ поддерживаемые версии сверять.
- **Content version cleanup** — удаление старых версий контента (`ContentVersionCleanupPolicy`), сильно ускоряет миграции.

## Теория

### Официальный путь (проверено по docs.umbraco.com 2026-12-18)

```mermaid
flowchart LR
    V8[Umbraco 8.18<br/>.NET FW 4.7.2] -->|копия БД, новая установка<br/>переписать код и шаблоны| V10[Umbraco 10<br/>содержит миграции из v8]
    V10 -->|NuGet major| V13[Umbraco 13 LTS<br/>.NET 8 · EOL 2026-12-14]
    V13 -->|NuGet major<br/>Bellissima, block-формат v15| V17[Umbraco 17 LTS<br/>.NET 10 · EOL 2028-11-27]
    V17 -.->|Umbraco 18/19 требуют ≥ 16.4| V19[19+<br/>.NET 11]
```

- Прямого апгрейда **с 8 на latest нет**: ASP.NET → ASP.NET Core. Документация предлагает поднять **чистую установку v10** на копии v8-БД (в v10 есть миграции схемы с v8), затем идти мажорами через NuGet.
- С v10 можно сразу на v13 (ближайший LTS). С **v13 — только на v17**: Umbraco 18+ не умеет апгрейдиться с версий старше 16.4.
- Контент-миграция block editors (v15) есть только в v15–v17; **пропустить v17 по дороге на 19 нельзя**.
- Каждый мажор = новая версия .NET (v13 — .NET 8, v17 — .NET 10).

### Что ломается на каждом переходе

| Переход | Главное | Кто страдает |
|---|---|---|
| 8 → 10/13 | ASP.NET Core, `appsettings.json` вместо `web.config`, новый namespace `Umbraco.Cms.*`, `IComposer`/notifications вместо events, ModelsBuilder modes, Forms только в БД | **Весь** кастомный C# и все `.cshtml` |
| 13 → 14 | AngularJS удалён → Bellissima; Nested Content, Grid Layout, legacy Media Picker **удалены**; macros удалены; Newtonsoft → System.Text.Json; `/umbraco/api` → Management API; иконки Lucide; Smidge удалён | Backoffice-плагины, property editors, RTE с макросами |
| 14 → 15 | Новый внутренний формат block editors → **долгая контент-миграция** (сайт недоступен на время); NuCache-снапшоты удалены (новый кеш); ModelsBuilder перегенерировать | Большие сайты, кастомный код на кеше |
| 15 → 16 | **TinyMCE удалён** → Tiptap RTE; асинхронные package migrations | Кастомные плагины TinyMCE, стили RTE |
| 16 → 17 | .NET 10; **системные даты в UTC** (миграция данных); InMemoryAuto ModelsBuilder и runtime compilation — отдельный пакет; HTTPS по умолчанию | Код с `DateTime.Now`, отчёты, интеграции по датам |

### Стратегия: «чистая установка + перенос» vs «апгрейд по месту»

| | По месту (NuGet по мажорам) | Новая установка 17 + перенос контента |
|---|---|---|
| Когда | v10–v13, умеренный кастом | v8 (обязательно), сильно запущенный v13 |
| Контент | Мигрирует автоматически | Через копию БД (v8 → v10) или Umbraco Deploy / uSync Complete export-import |
| Кастом | Правится итеративно | Переписывается на чистом листе |
| Риск | Накопленный мусор схемы переезжает | Больше работы, но чище результат |

### Подготовка данных до 14-го мажора

Nested Content и Grid Layout в v14 **удалены** — их данные нужно конвертировать, пока вы ещё на v13 (или раньше):

1. Инвентаризация: какие data types используют `Umbraco.NestedContent`, `Umbraco.Grid`, `Umbraco.MediaPicker` (legacy), макросы в RTE.
2. Создать Block List / Block Grid эквиваленты (element types на основе тех же doc types).
3. Конвертировать значения — uSync.Migrations (⚠️), Umbraco Deploy или свой migration на `IMigration`/`AsyncMigrationBase`.
4. Переписать представления под `BlockListModel` / `BlockGridModel`.
5. Макросы в RTE → blocks в RTE или partial views.

### uSync в апгрейде

uSync — главный инструмент воспроизводимости: схема в git, импорт на каждом окружении. На апгрейде: (1) экспорт полной схемы со старой версии, (2) апгрейд, (3) **повторный экспорт** — формат файлов и алиасы editors меняются между мажорами (Umbraco прямо предупреждает: импорт старых артефактов может вернуть data type на старый editor). Типичный рабочий конфиг: `ImportAtStartup: None`, `ExportOnSave: Settings`, контент-хендлеры отключены — то есть uSync отвечает за **схему**, а контент едет с БД. Это правильная модель для апгрейда.

### Время контент-миграции

На больших БД миграции идут часами (время миграции остаётся большим даже после правки конфига). Сокращают время:
- **content version cleanup** до апгрейда (официальная рекомендация для v15);
- очистка recycle bin, audit log, старых redirect URL;
- `startupTimeLimit` в `web.config` для IIS и увеличенный `Connect Timeout`/`Command Timeout`;
- прогон миграции на копии prod-БД с замером — это вход для плана cutover (урок 6–7);
- для v15 — опция `ConvertBlockEditorPropertiesOptions.ParallelizeMigration` (opt-in, есть откат при сбое).

## Практика

### Unattended upgrade и таймауты (appsettings.json)

```json
{
  "ConnectionStrings": {
    "umbracoDbDSN": "Server=sql;Database=BrandSite;User Id=umb;Password=***;TrustServerCertificate=True;Connect Timeout=60;Command Timeout=3600"
  },
  "Umbraco": {
    "CMS": {
      "Unattended": { "UpgradeUnattended": true },
      "Content": {
        "ContentVersionCleanupPolicy": {
          "EnableCleanup": true,
          "KeepAllVersionsNewerThanDays": 7,
          "KeepLatestVersionPerDayForDays": 30
        }
      }
    }
  }
}
```

После успешного апгрейда `UpgradeUnattended` выключают обратно — чтобы случайный деплой новой версии не запустил миграцию на проде без окна.

### Инвентаризация legacy-editors SQL-запросом (v8–v13)

```sql
SELECT dt.propertyEditorAlias, n.text AS DataTypeName, COUNT(pt.id) AS PropertyCount
FROM umbracoDataType dt
JOIN umbracoNode n ON n.id = dt.nodeId
LEFT JOIN cmsPropertyType pt ON pt.dataTypeId = dt.nodeId
WHERE dt.propertyEditorAlias IN
  ('Umbraco.NestedContent', 'Umbraco.Grid', 'Umbraco.MediaPicker', 'Umbraco.MultipleMediaPicker',
   'Umbraco.TinyMCE', 'Our.Umbraco.NestedContent')
GROUP BY dt.propertyEditorAlias, n.text
ORDER BY PropertyCount DESC;
```

Результат — прямой вход в оценку: каждая строка = data type, который нужно заменить, плюс все шаблоны, где он рендерится.

### Опт-аут/параллелизация block-миграции v15 (по docs.umbraco.com)

```csharp
using Umbraco.Cms.Core.Composing;
using Umbraco.Cms.Infrastructure.Migrations.Upgrade.V_15_0_0;

public sealed class BlockMigrationOptionsComposer : IComposer
{
    [Obsolete]
    public void Compose(IUmbracoBuilder builder)
        => builder.Services.Configure<ConvertBlockEditorPropertiesOptions>(o =>
        {
            o.ParallelizeMigration = true; // opt-in; при сбое — откат и повтор без параллелизма
        });
}
```

### Перенос AngularJS-дашборда в Bellissima (минимальный манифест)

```json
{
  "$schema": "../../umbraco-package-schema.json",
  "name": "BrandSite.Dashboards",
  "version": "1.0.0",
  "extensions": [
    {
      "type": "dashboard",
      "alias": "BrandSite.Dashboard.Stats",
      "name": "Brand stats",
      "element": "/App_Plugins/BrandSite/stats-dashboard.js",
      "meta": { "label": "Статистика", "pathname": "stats" },
      "conditions": [ { "alias": "Umb.Condition.SectionAlias", "match": "Umb.Section.Content" } ]
    }
  ]
}
```

Сам элемент — `UmbLitElement` на TypeScript (Vite-сборка), данные — через свой Management API-контроллер. На каждый AngularJS-плагин закладывайте **переписывание**, а не порт.

### Чеклист релиза апгрейда

- [ ] Пакеты (Forms, Deploy, uSync, community) имеют версии под целевой мажор
- [ ] Прогон на копии prod-БД, замер времени миграции
- [ ] Повторный экспорт uSync после апгрейда, коммит в git
- [ ] ModelsBuilder перегенерирован, проект собирается без obsolete-warnings «removal in next major»
- [ ] Регресс-тест ключевых шаблонов (Playwright / визуальные скриншоты)
- [ ] Examine-индексы перестроены
- [ ] План отката: бэкап БД + предыдущий артефакт; после старта миграции старая версия БД уже не откроет

## Грабли

> [!warning] «Переедем с 13 сразу на 19»
> Нельзя: 18+ апгрейдится только с 16.4+, а контент-миграция block editors есть только в 15–17. Путь 13 → 17 → 19 обязателен.

> [!warning] Nested Content обнаружили на v14
> После апгрейда на 14 Nested Content-свойства не редактируются. Конвертация должна быть сделана **до** 14-го мажора — это отдельный шаг плана, а не «потом поправим».

> [!warning] Импорт старых uSync-файлов после апгрейда
> Файлы, экспортированные до апгрейда, содержат старые алиасы и конфигурацию editors. Импорт может откатить data type. Экспортируйте заново на каждом окружении после апгрейда.

> [!warning] Миграция блокирует сайт
> Контент-миграция v15 и большие v8 → v10 миграции делают сайт недоступным на часы. Нужны окно обслуживания, read-only режим/статическая заглушка через фасад и заранее замеренное время.

> [!warning] Даты «съехали» после v17
> Системные даты переводятся в UTC. Код, сравнивающий `DateTime.Now` с `UpdateDate`, интеграции и отчёты дадут сдвиг на часовой пояс (для Израиля — 2–3 часа).

> [!warning] Пакет без поддержки целевого мажора
> Один community-пакет без версии под v17 блокирует весь апгрейд. Проверка Marketplace «Umbraco versions» — первым шагом discovery.

## 💡 Архитектор-угол

Апгрейд Umbraco — это **программа релизов**, а не тикет. Разбивайте на: (1) discovery + инвентаризация (SQL выше, пакеты, плагины), (2) подготовка данных на текущей версии (Block List/Grid, cleanup версий), (3) платформенный шаг (8 → 13 или 13 → 17), (4) backoffice-расширения (Bellissima), (5) RTE (Tiptap), (6) cutover. Каждый шаг выпускается отдельно, если это возможно. Для агентства это ещё и **продукт**: шаблонная оценка по метрикам (число doc types, data types legacy, AngularJS-плагинов, шаблонов, размер БД) превращает каждый следующий апгрейд в предсказуемую работу — сравните с вашей оценочной практикой и уроком 7.

## Самопроверка

> [!question]- Почему с v8 нельзя «обновить NuGet» до v13?
> v8 работает на ASP.NET (.NET Framework), v9+ — на ASP.NET Core. Переносится только БД (через чистую установку v10, содержащую миграции с v8); весь кастомный код, шаблоны и конфигурация переписываются.

> [!question]- Какой обязательный путь с v13 до v19?
> 13 → 17 (LTS) → 19. Umbraco 18+ апгрейдится только с 16.4+, а контент-миграция block editors (v15) включена только в 15–17.

> [!question]- Что нужно сделать до перехода на v14?
> Конвертировать Nested Content → Block List/Grid, Grid Layout → Block Grid, legacy Media Picker → Media Picker, убрать макросы из RTE; спланировать переписывание AngularJS-расширений на Web Components.

> [!question]- Как сократить время контент-миграции?
> Content version cleanup, очистка корзины/аудита/redirect-таблиц до апгрейда, прогон на копии prod с замером, увеличенные таймауты, для v15 — opt-in параллельная миграция.

> [!question]- Почему uSync-экспорт нужно делать заново после апгрейда?
> Между мажорами меняются алиасы и конфигурация property editors и формат файлов; импорт старых артефактов может вернуть data type на старый editor или сломать схему.

> [!question]- Что изменилось с датами в v17 и чем это опасно?
> Системные даты хранятся в UTC (миграция данных). Код и интеграции, рассчитывающие на локальное время сервера, дают сдвиги — нужна ревизия работы с датами.

## Задание

- [ ] Выполните SQL-инвентаризацию BrandSite (v8) и составьте таблицу: data type → замена → шаблоны.
- [ ] Пройдите путь на копии БД: v8.18 → чистый v10 → v13; замерьте время миграции.
- [ ] На v13 конвертируйте Nested Content → Block List, Grid → Block Grid; перепишите 2 шаблона.
- [ ] Поднимите до v17, перепишите AngularJS-дашборд в Bellissima-манифест + Lit-элемент.
- [ ] Повторно экспортируйте uSync, закоммитьте и опишите шаги в `docs/modernization/05-umbraco.md` (с замерами времени).
