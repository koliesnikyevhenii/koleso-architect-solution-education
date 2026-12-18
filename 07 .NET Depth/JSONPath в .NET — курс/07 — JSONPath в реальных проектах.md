[[06 — JSON Pointer, JSON Patch и альтернативы|← Урок 6]] · [[00 — Оглавление|Оглавление]] · Следующий: [[08 — Практикум и итоговый тест]]

# Урок 7 — JSONPath в реальных проектах

> [!summary] Коротко
> JSONPath окупается в трёх местах: **конфигурируемые маппинги интеграций**, **правила/маршрутизация по payload** и **тесты API**. Чтобы он не стал источником тихих багов, нужны: валидация путей на старте, явная обработка «0 / 1 / много», типизация на выходе, кеш разобранных путей, лимиты для пользовательских запросов и тесты на реальных образцах payload.

## Цель

Знать production-паттерны и антипаттерны использования JSONPath в .NET-сервисах.

## Термины

- **Mapping config** — словарь «наше поле → JSONPath в payload партнёра», хранится в конфиге/БД.
- **Cardinality** — сколько узлов ожидаем: `Single`, `Optional`, `Many`.
- **Golden sample** — сохранённый реальный payload, на котором тестируются пути.
- **Fail fast** — ошибка конфигурации обнаруживается при старте, а не в 3 часа ночи на проде.
- **ReDoS** — отказ в обслуживании через «тяжёлое» регулярное выражение.

## Теория

### Паттерн 1. Конфигурируемый маппинг интеграции

```mermaid
flowchart LR
    W[Webhook партнёра] --> API[Minimal API]
    DB[(Mapping config<br/>поле → JSONPath + тип + cardinality)] -->|на старте:<br/>Parse + validate| C[JsonPath cache]
    API --> M[Mapper]
    C --> M
    M -->|типизированный DTO| V[Валидация<br/>FluentValidation / DataAnnotations]
    V --> H[Бизнес-логика]
    M -. "не найдено / много / не тот тип" .-> L[Лог с Location + алерт]
```

Правило: JSONPath живёт **только на границе** (вход интеграции). Дальше по системе ходит типизированный DTO, а не `JsonNode`.

Описание поля в конфиге — не просто строка:

```json
{
  "Partner": "acme",
  "Fields": [
    { "Name": "OrderId", "Path": "$.data.order.reference", "Type": "string",  "Cardinality": "Single" },
    { "Name": "Total",   "Path": "$.data.order.amounts.total", "Type": "decimal", "Cardinality": "Single" },
    { "Name": "Coupon",  "Path": "$.data.order.coupon.code", "Type": "string", "Cardinality": "Optional" },
    { "Name": "Emails",  "Path": "$.data.customer.contacts[?@.type == 'email'].value", "Type": "string", "Cardinality": "Many" }
  ]
}
```

### Паттерн 2. Правила и маршрутизация

```csharp
// правило из БД: "если в заказе есть позиция с qty > 100 → ручная проверка"
public sealed record Rule(string Name, JsonPath Condition, string Action);

var actions = rules
    .Where(r => r.Condition.Evaluate(payload).Matches!.Count > 0)
    .Select(r => r.Action);
```

Условие «nodelist не пуст» — простая и переносимая семантика для правил. Не пытайся строить на JSONPath сложную логику с ветвлениями — это работа для rules engine или кода.

### Паттерн 3. Тесты API

```csharp
[Fact]
public async Task Search_returns_only_active_products()
{
    var json = await _client.GetStringAsync("/api/products?q=bike");
    var doc = JsonNode.Parse(json);

    var inactive = JsonPath.Parse("$.items[?@.status != 'active']").Evaluate(doc).Matches!;
    inactive.Should().BeEmpty(because: string.Join(", ", inactive.Select(m => m.Location)));

    JsonPath.Parse("$.paging.total").Evaluate(doc).Matches!.Should().ContainSingle();
}
```

Плюс: не нужно описывать весь DTO ответа ради одного утверждения. Минус: тест не ловит переименование полей, которые он не проверяет, — для контракта нужны snapshot/contract-тесты (Verify, Pact).

### Производительность

| Приём | Почему |
|---|---|
| `Parse` один раз, кеш `JsonPath` | Разбор грамматики дороже, чем само вычисление на маленьком документе |
| Явные пути вместо `$..x` | `..` обходит всё дерево |
| Не держать большие документы в DOM, если нужно 2 поля | `Utf8JsonReader` или десериализация в маленький DTO дешевле `JsonNode` на 50 МБ |
| Hot path → типизированная модель | В горячем цикле JSONPath проигрывает source-generated `JsonSerializer` |
| Мерить | BenchmarkDotNet на своих payload, а не по чужим бенчмаркам |

### Безопасность

Если запросы JSONPath задают **пользователи** (админка, low-code конструктор, API-параметр):

- Разбирать через `TryParse`, отдавать 400 на ошибку, не 500.
- Ограничить **длину** запроса и запретить расширения библиотеки.
- Regex (`match`/`search`, `=~` в Newtonsoft) — с **таймаутом**; в Newtonsoft — `JsonSelectSettings.RegexMatchTimeout`.
- Ограничить **размер документа** и время вычисления (`CancellationToken` с таймаутом вокруг обработки).
- Никаких библиотек с eval-выражениями. Пример из JS-мира: `jsonpath-plus` имел RCE через script-выражения (CVE-2024-21534) — ровно та причина, по которой RFC 9535 их убрал.
- Запрос не должен давать доступ к данным, которые пользователь не вправе видеть: JSONPath — это выборка из уже авторизованного документа, а не механизм авторизации.

> [!tip] Для моих проектов (Umbraco / интеграции)
> - Ответы внешних API и webhook-и (платёжки, CRM, госсервисы) с часто меняющейся структурой — кандидат на маппинг через конфиг.
> - Umbraco Delivery API / Block List JSON в тестах — удобно проверять JSONPath'ом выборочные поля без генерации моделей.
> - Если проект ещё на Newtonsoft (Umbraco 8 / legacy) — `SelectTokens`; новый код на STJ — JsonPath.Net.

## Практика (C#)

Маппер с cardinality и валидацией на старте:

```csharp
public enum Cardinality { Single, Optional, Many }
public sealed record FieldMap(string Name, string Path, Cardinality Cardinality);

public sealed class PayloadMapper
{
    private readonly (FieldMap Map, JsonPath Path)[] _fields;

    public PayloadMapper(IEnumerable<FieldMap> config) =>
        _fields = config.Select(f => JsonPath.TryParse(f.Path, out var p)
                ? (f, p)
                : throw new InvalidOperationException($"Invalid JSONPath for {f.Name}: {f.Path}"))
            .ToArray();                                      // fail fast при старте

    public MapResult Map(JsonNode payload)
    {
        var values = new Dictionary<string, JsonNode?>();
        var errors = new List<string>();

        foreach (var (map, path) in _fields)
        {
            var matches = path.Evaluate(payload).Matches!;
            switch (map.Cardinality, matches.Count)
            {
                case (Cardinality.Many, _):
                    values[map.Name] = new JsonArray(matches.Select(m => m.Value?.DeepClone()).ToArray());
                    break;
                case (_, 1):
                    values[map.Name] = matches[0].Value?.DeepClone();
                    break;
                case (Cardinality.Optional, 0):
                    values[map.Name] = null;
                    break;
                case (_, 0):
                    errors.Add($"{map.Name}: required, not found at {map.Path}");
                    break;
                default:
                    errors.Add($"{map.Name}: expected 1, got {matches.Count} at " +
                               string.Join(", ", matches.Select(m => m.Location)));
                    break;
            }
        }
        return new MapResult(values, errors);
    }
}

public sealed record MapResult(IReadOnlyDictionary<string, JsonNode?> Values, IReadOnlyList<string> Errors);
```

`DeepClone()` нужен, потому что `JsonNode` может иметь только одного родителя: вставить найденный узел в новый `JsonArray` без клонирования нельзя.

## Грабли

> [!warning] Пустой результат молча превращается в `default`
> `SelectValue<decimal>` вернул `0`, потому что партнёр переименовал поле, — и заказ ушёл с нулевой суммой. Обязательные поля должны давать **ошибку**, а не `default`.

> [!warning] `JsonNode` гуляет по всей системе
> Если результат JSONPath не превращается в DTO на границе, нетипизированность расползается по сервисам и тестам.

> [!warning] Пути без тестов
> Путь в БД поменяли руками — сломали интеграцию. Храни golden samples каждого партнёра и прогоняй все пути на них в CI (и при изменении конфига).

> [!warning] Различия диалектов в смешанном стеке
> .NET-сервис на Newtonsoft и Node-сервис на RFC-библиотеке читают одну таблицу маппингов → разные результаты фильтров с `==` и отсутствующими полями (уроки 3–4).

## Самопроверка

> [!question]- Почему JSONPath лучше держать только на границе системы?
> Он нетипизирован и ошибки в путях проявляются в рантайме. На границе мы превращаем результат в DTO и валидируем — дальше система работает с типами.

> [!question]- Зачем cardinality в описании поля?
> Чтобы «не найдено» и «найдено несколько» были явными ошибками или явно разрешёнными случаями, а не тихим `null`/первым элементом.

> [!question]- Какие три меры обязательны, если JSONPath вводит пользователь?
> `TryParse` + 400 на ошибку; лимиты (длина запроса, размер документа, время); таймаут regex и запрет расширений/eval.

> [!question]- Почему нужен `DeepClone()` при сборе узлов в новый `JsonArray`?
> В STJ узел `JsonNode` может принадлежать только одному родителю; добавление узла, у которого уже есть родитель, бросает исключение.

## Задание

- [ ] Сохранить 2–3 реальных payload одной интеграции из проекта как golden samples (без персональных данных).
- [ ] Написать для них маппинг-конфиг и тест, который проверяет, что все обязательные поля находятся.
