[[03 — Фильтры и функции|← Урок 3]] · [[00 — Оглавление|Оглавление]] · Следующий: [[05 — System.Text.Json и JsonPath.Net]]

# Урок 4 — Newtonsoft.Json: SelectToken

> [!summary] Коротко
> В Newtonsoft JSONPath — это `JToken.SelectToken(path)` (один узел) и `SelectTokens(path)` (много). Диалект появился задолго до RFC 9535 и **не совместим со стандартом**: фильтр пишется `?(...)`, есть regex `=~ /.../i`, строгие `===`/`!==`, нет функций `length/count/match/search/value`, `$` можно не писать. Для legacy-кода — нормальный рабочий инструмент; для нового кода на STJ — нет.

## Цель

Уверенно пользоваться `SelectToken`/`SelectTokens`, знать их исключения и настройки и понимать, что сломается при переходе на RFC 9535.

## Термины

- **`JToken`** — базовый тип DOM в Newtonsoft (`JObject`, `JArray`, `JValue`, `JProperty`).
- **`SelectToken(path)`** — вернуть **один** токен или `null`; если совпадений несколько — исключение.
- **`SelectTokens(path)`** — `IEnumerable<JToken>`, ленивый.
- **`errorWhenNoMatch`** — параметр/настройка: бросить `JsonException`, если ничего не найдено.
- **`JsonSelectSettings`** — настройки выбора: `ErrorWhenNoMatch`, `RegexMatchTimeout` (Newtonsoft 13.x).
- **`JToken.Path`** — путь токена в стиле `store.book[0].title` (без `$`).

## Теория

### API

```csharp
JObject o = JObject.Parse(json);

JToken? title  = o.SelectToken("$.store.book[0].title");            // один или null
IEnumerable<JToken> prices = o.SelectTokens("$..price");             // много
JToken must    = o.SelectToken("$.store.bicycle.color", errorWhenNoMatch: true)!; // JsonException, если нет

var settings = new JsonSelectSettings
{
    ErrorWhenNoMatch  = false,
    RegexMatchTimeout = TimeSpan.FromMilliseconds(100)               // защита от ReDoS в =~
};
var cheap = o.SelectTokens("$.store.book[?(@.price < 10)].title", settings);

// значение
string? t = (string?)o.SelectToken("$.store.book[0].title");
decimal p = o.SelectToken("$.store.bicycle.price")!.Value<decimal>();
```

```mermaid
flowchart TD
    Q[SelectToken path] --> C{Сколько совпадений?}
    C -- 0 --> Z{errorWhenNoMatch?}
    Z -- false --> N[null]
    Z -- true --> E1[JsonException]
    C -- 1 --> T[JToken]
    C -- >1 --> E2[JsonException:<br/>Path returned multiple tokens]
```

### Диалект Newtonsoft vs RFC 9535

| Возможность | Newtonsoft | RFC 9535 |
|---|---|---|
| Начало с `$` | Необязательно: `"store.book[0]"` работает | Обязательно |
| Синтаксис фильтра | `[?(@.price < 10)]` — скобки обязательны | `[?@.price < 10]`, скобки опциональны |
| Regex | `[?(@.name =~ /^Mob.*$/i)]` — .NET Regex с флагами | `match()`/`search()`, I-Regexp, без флагов |
| Строгое равенство | `===`, `!==`; `==` может приводить типы | Только `==`/`!=`, без приведения типов |
| Функции `length/count/match/search/value` | Нет | Есть |
| Отрицательный индекс / slice | Поддерживается (`[-1:]`, `[::2]`) | Поддерживается |
| Результат | `JToken` (значение со ссылкой на родителя) | Nodelist (значение + Normalized Path) |
| Путь найденного узла | `token.Path` → `store.book[0].title` | `$['store']['book'][0]['title']` |
| Ошибка «не найдено» | Настраивается `ErrorWhenNoMatch` | Пустой nodelist, не ошибка |

> [!note] Плюс Newtonsoft-модели
> `JToken` знает своего **родителя** (`token.Parent`), поэтому найденный узел можно сразу изменить или удалить: `token.Replace(...)`, `token.Remove()`. Это удобно для «найти и поправить» в больших JSON.

### Поиск и изменение

```csharp
// поднять цену всех fiction на 10%
foreach (var price in o.SelectTokens("$.store.book[?(@.category == 'fiction')].price").ToList())
    price.Replace(Math.Round(price.Value<decimal>() * 1.1m, 2));

// удалить все isbn
foreach (var isbn in o.SelectTokens("$..isbn").ToList())
    isbn.Parent!.Remove();          // Parent — JProperty "isbn": "..."
```

`.ToList()` обязателен: `SelectTokens` ленивый, а изменять коллекцию во время перечисления нельзя.

## Практика (C#)

Сценарий: в legacy-сервисе маппинг полей внешнего API лежит в `appsettings.json`.

```json
"PartnerMapping": {
  "OrderId":  "$.data.order.reference",
  "Total":    "$.data.order.amounts.total",
  "Emails":   "$.data.customer.contacts[?(@.type == 'email')].value"
}
```

```csharp
public sealed class NewtonsoftMapper(IOptions<Dictionary<string, string>> mapping)
{
    public Dictionary<string, JToken?> Map(string json)
    {
        var root = JToken.Parse(json);
        var result = new Dictionary<string, JToken?>();
        foreach (var (field, path) in mapping.Value)
        {
            var tokens = root.SelectTokens(path).ToList();
            result[field] = tokens.Count switch
            {
                0 => null,
                1 => tokens[0],
                _ => new JArray(tokens)          // несколько значений → массив
            };
        }
        return result;
    }
}
```

## Грабли

> [!warning] `SelectToken` с wildcard/фильтром
> `SelectToken("$..price")` упадёт с `JsonException: Path returned multiple tokens`, если цен больше одной. Для запросов, которые **могут** вернуть много, — только `SelectTokens`.

> [!warning] `null` из `SelectToken` — это «не найдено» или JSON-`null`?
> Для поля со значением `null` вернётся `JValue` с `Type == JTokenType.Null`, а не C#-`null`. C#-`null` — «узла нет». Проверяй оба случая.

> [!warning] Перенос выражений в другой движок
> `=~`, `===`, `?(` без `$` в начале — всё это не RFC. Запросы из конфига Newtonsoft-сервиса не заработают как есть в JsonPath.Net, Python `jsonpath-rfc9535` или JS. Перед миграцией прогоняй каждый путь через оба движка (урок 5).

> [!warning] Regex без таймаута
> `=~` использует .NET `Regex`. Если пути приходят от пользователей — задай `RegexMatchTimeout`, иначе катастрофический backtracking подвесит поток.

> [!warning] `JToken.Path` ≠ JSONPath-запрос
> `token.Path` выдаёт `store.book[0].title` без `$`, а для «неудобных» имён — `['first-name']`. Он годится для логов, но не как Normalized Path.

## Самопроверка

> [!question]- Что делает `SelectToken`, если совпадений три?
> Бросает `JsonException` («Path returned multiple tokens»). Нужен `SelectTokens`.

> [!question]- Как в Newtonsoft искать регистронезависимо по regex и как то же сделать в RFC 9535?
> Newtonsoft: `[?(@.author =~ /tolkien/i)]`. RFC 9535: флагов нет, `[?search(@.author, '[Tt]olkien')]`.

> [!question]- Зачем `.ToList()` перед изменением найденных токенов?
> `SelectTokens` перечисляет дерево лениво; изменение дерева во время перечисления ломает обход. `.ToList()` сначала собирает все токены.

> [!question]- Почему `[?(@.id == '42')]` в Newtonsoft может найти `{"id": 42}`, а в RFC — нет?
> `==` в Newtonsoft допускает приведение типов (для строгого сравнения есть `===`). В RFC 9535 строка и число никогда не равны.

## Задание

- [ ] В своём проекте найти все `SelectToken`/`SelectTokens` и отметить те, что используют `=~`, `===` или пути без `$` — это то, что сломается при переходе на RFC.
- [ ] Переписать пример «удалить все isbn» так, чтобы в лог писался `token.Path` каждого удалённого поля.
