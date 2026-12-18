[[04 — Newtonsoft.Json — SelectToken|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — JSON Pointer, JSON Patch и альтернативы]]

# Урок 5 — System.Text.Json и JsonPath.Net

> [!summary] Коротко
> В **System.Text.Json** JSONPath-запросов нет и не планировалось: есть DOM (`JsonNode`, `JsonElement`) и метод `JsonNode.GetPath()`. Для запросов по RFC 9535 берём **JsonPath.Net** (json-everything, пакет `JsonPath.Net`, на 2026-12 — v3.2.x): `JsonPath.Parse(...)` один раз, `Evaluate(node)` сколько угодно, результат — nodelist с `Value` и Normalized Path в `Location`.

## Цель

Писать JSONPath-запросы поверх STJ, кешировать разобранные пути и перенести запросы со старого диалекта Newtonsoft.

## Термины

- **`JsonNode`** — изменяемый DOM STJ (`JsonObject`, `JsonArray`, `JsonValue`). Знает родителя.
- **`JsonElement`** / **`JsonDocument`** — неизменяемый read-only DOM, быстрее и экономнее, но требует `Dispose`.
- **`JsonNode.GetPath()`** — путь узла от корня: `$.store.book[0].title` (.NET 6+).
- **`JsonPath`** (JsonPath.Net) — разобранный (скомпилированный) запрос, потокобезопасный и переиспользуемый.
- **`PathResult`** — результат `Evaluate`: `Matches` (nodelist) или ошибка.
- **`Node`** — элемент результата: `Value` (`JsonNode?`) + `Location` (Normalized Path).
- **Extensions** — нестандартные возможности JsonPath.Net (арифметика, `in`, пути от `@`), выключенные по умолчанию.

## Теория

### Что есть в STJ «из коробки»

```csharp
var doc = JsonNode.Parse(json)!;

// навигация индексаторами — аналог singular query
string? title = (string?)doc["store"]?["book"]?[0]?["title"];

// путь узла (обратная задача)
var node = doc["store"]!["book"]![2]!["isbn"]!;
Console.WriteLine(node.GetPath());          // $.store.book[2].isbn
```

Индексаторы закрывают **singular query** без wildcard и фильтров. Как только нужен `*`, `..` или `[?...]` — нужна библиотека (или LINQ поверх `JsonArray`, если путь всё равно захардкожен).

### JsonPath.Net

```bash
dotnet add package JsonPath.Net
```

```csharp
using System.Text.Json.Nodes;
using Json.Path;

var path = JsonPath.Parse("$.store.book[?@.price < 10].title");   // при неверном синтаксисе бросает исключение
var result = path.Evaluate(JsonNode.Parse(json));

foreach (var match in result.Matches!)
    Console.WriteLine($"{match.Location} = {match.Value}");
// $['store']['book'][0]['title'] = Sayings of the Century
// $['store']['book'][2]['title'] = Moby Dick

// безопасный разбор пользовательского ввода
if (!JsonPath.TryParse(userInput, out var userPath))
    return Results.BadRequest("Invalid JSONPath");
```

```mermaid
flowchart LR
    S["строка запроса<br/>(конфиг, БД)"] -->|"JsonPath.Parse — 1 раз"| P[JsonPath<br/>кешировать]
    J[JSON payload] -->|JsonNode.Parse| N[JsonNode]
    P --> E[Evaluate]
    N --> E
    E --> R[PathResult.Matches]
    R --> V["Node.Value"]
    R --> L["Node.Location<br/>$['a'][0]"]
```

### Кеширование путей

`Parse` — это разбор грамматики; делать его на каждый запрос HTTP расточительно. `JsonPath` неизменяем — держи его в словаре:

```csharp
public sealed class JsonPathCache
{
    private readonly ConcurrentDictionary<string, JsonPath> _cache = new();
    public JsonPath Get(string query) => _cache.GetOrAdd(query, JsonPath.Parse);
}
```

Если пути из конфига — разбери их **на старте** (fail fast): битый путь должен ронять запуск, а не первый реальный запрос.

### Расширения и свои функции

- JsonPath.Net умеет нестандартные вещи (арифметика в выражениях, оператор `in`, относительный путь от `@`, JSON-литералы объектов/массивов) — включаются через `PathParsingOptions`.
- Свои функции регистрируются в `FunctionRepository` (типы `ValueFunctionDefinition`, `LogicalFunctionDefinition`, `NodelistFunctionDefinition`).
- Любое расширение = запрос **непереносим** в другие RFC-движки. Используй осознанно.

> [!note] API меняется между мажорными версиями
> Названия флагов опций и интерфейс функций сверяй с docs.json-everything.net/path перед использованием (проверено на v3.2.1, 2026-12).

### Альтернатива: Hyperbee.Json

Тоже RFC 9535, работает и с `JsonElement` (без аллокаций изменяемого DOM), и с `JsonNode`. Стоит рассмотреть, если документы большие и только читаются. Перед выбором — сравнить на своих данных через BenchmarkDotNet.

### Миграция с Newtonsoft

| Newtonsoft | RFC 9535 (JsonPath.Net) |
|---|---|
| `store.book[0]` (без `$`) | `$.store.book[0]` |
| `[?(@.price < 10)]` | `[?@.price < 10]` (скобки можно оставить) |
| `[?(@.name =~ /^Mob/i)]` | `[?search(@.name, '^[Mm]ob')]` |
| `[?(@.id === 5)]` | `[?@.id == 5]` |
| `[?(@.id == '5')]` (найдёт и число) | Решить явно: `[?@.id == 5 \|\| @.id == '5']` |
| `SelectToken` → один или исключение | `Matches.Count` проверяешь сам |
| `token.Path` | `node.Location` (Normalized Path) |

Стратегия: собрать все пути из конфигов → прогнать каждый на **одном и том же** наборе реальных payload через оба движка → сравнить результаты в тесте → только потом переключать.

## Практика (C#)

Обёртка «получить одно значение или ошибку», которая пригодится в уроках 7–8:

```csharp
public static class JsonPathExtensions
{
    public static JsonNode? SelectSingle(this JsonNode root, JsonPath path)
    {
        var matches = path.Evaluate(root).Matches!;
        return matches.Count switch
        {
            0 => null,
            1 => matches[0].Value,
            _ => throw new InvalidOperationException(
                     $"Path {path} returned {matches.Count} nodes: " +
                     string.Join(", ", matches.Select(m => m.Location)))
        };
    }

    public static T? SelectValue<T>(this JsonNode root, JsonPath path) =>
        root.SelectSingle(path) is JsonValue v && v.TryGetValue<T>(out var t) ? t : default;
}

// использование
var total = doc.SelectValue<decimal>(cache.Get("$.data.order.amounts.total"));
```

## Грабли

> [!warning] Парсить путь в цикле
> `JsonPath.Parse(q).Evaluate(...)` внутри `foreach` по тысячам сообщений — лишняя работа на каждое сообщение. Парсинг — один раз, кеш.

> [!warning] `JsonValue.TryGetValue<T>` и числа-строки
> `TryGetValue<decimal>` вернёт `false` для `"12.5"` в кавычках. Внешние API часто так делают — либо нормализуй, либо пробуй `string` и `decimal.TryParse` с `CultureInfo.InvariantCulture`.

> [!warning] `JsonDocument` без `using`
> Если работаешь через `JsonElement` (Hyperbee или вручную) — `JsonDocument` арендует буферы из пула. Забытый `Dispose` = утечка pooled-памяти.

> [!warning] Расширения «случайно»
> Включили `in` или арифметику «для удобства» — и запросы из БД больше не проверить онлайн-тестером RFC 9535 и не перенести в другой сервис. Держи расширения выключенными по умолчанию.

## Самопроверка

> [!question]- Что вернёт `JsonNode.GetPath()` и чем это отличается от `Node.Location`?
> `GetPath()` — путь в dot-нотации `$.store.book[0].title`. `Location` в JsonPath.Net — Normalized Path по RFC: `$['store']['book'][0]['title']`.

> [!question]- Почему разобранный `JsonPath` стоит кешировать?
> Разбор строки — затратная операция, а `JsonPath` неизменяем и потокобезопасен. Один объект можно применять к любому количеству документов.

> [!question]- Как перевести `[?(@.title =~ /ring/i)]` на RFC 9535?
> `[?search(@.title, '[Rr]ing')]` — флагов нет, регистр задаётся классом символов; `search` ищет подстроку.

> [!question]- Когда JsonPath.Net не нужен, хотя проект на STJ?
> Когда путь фиксирован и без wildcard/фильтров — хватит индексаторов `JsonNode` или десериализации в модель.

## Задание

- [ ] Создать консольный проект, подключить `JsonPath.Net`, сделать `JsonPathCache` и `SelectValue<T>`.
- [ ] Взять 3 пути из Newtonsoft-конфига (урок 4), перевести на RFC 9535 и написать тест, который сравнивает результаты обоих движков на одном payload.
