[[05 — System.Text.Json и JsonPath.Net|← Урок 5]] · [[00 — Оглавление|Оглавление]] · Следующий: [[07 — JSONPath в реальных проектах]]

# Урок 6 — JSON Pointer, JSON Patch и альтернативы

> [!summary] Коротко
> JSONPath — **поиск** (0..N узлов по условию). **JSON Pointer** (RFC 6901, `/store/book/0`) — **адрес** ровно одного узла, на нём построен **JSON Patch** (RFC 6902) и `$ref` в JSON Schema/OpenAPI. Для **трансформации** JSON (собрать новый документ) лучше подходят **JMESPath**, **JSONata** или **jq**. Выбор инструмента зависит от задачи: найти, адресовать, изменить или преобразовать.

## Цель

Не забивать гвозди JSONPath'ом: знать соседние стандарты и инструменты и уметь выбрать нужный.

## Термины

- **JSON Pointer** (RFC 6901) — строка `/a/b/0`; `~1` = `/`, `~0` = `~` в имени ключа. Пустая строка — весь документ.
- **JSON Patch** (RFC 6902) — массив операций `add`, `remove`, `replace`, `move`, `copy`, `test` с путями-pointer'ами. Content-Type `application/json-patch+json`.
- **JSON Merge Patch** (RFC 7396) — патч в виде частичного объекта; `null` = удалить поле.
- **JMESPath** — язык запросов с проекциями и функциями; встроен в `--query` у **AWS CLI** и **Azure CLI**.
- **JSONata** — язык запросов и трансформации; в AWS Step Functions доступен как альтернатива JSONPath (с ноября 2024).
- **jq** — CLI-утилита и язык для фильтрации/трансформации JSON в shell.

## Теория

### Выбор инструмента

```mermaid
flowchart TD
    T{Что нужно сделать?} --> A[Указать на ОДИН узел<br/>по известному адресу]
    T --> B[НАЙТИ узлы<br/>по шаблону / условию]
    T --> C[ИЗМЕНИТЬ документ<br/>описанием изменений]
    T --> D[ПРЕОБРАЗОВАТЬ в другую<br/>структуру]
    A --> PTR[JSON Pointer<br/>/data/order/id]
    B --> JP[JSONPath RFC 9535]
    C --> PATCH[JSON Patch / Merge Patch]
    D --> TR[JSONata / JMESPath / jq<br/>или C# + модель]
```

### JSON Pointer vs JSONPath

| | JSON Pointer | JSONPath |
|---|---|---|
| Стандарт | RFC 6901 (2013) | RFC 9535 (2024) |
| Пример | `/store/book/0/title` | `$.store.book[0].title` |
| Результат | Ровно один узел или ошибка | Nodelist 0..N |
| Wildcard, фильтры, `..` | Нет | Есть |
| Последний элемент массива | Только для `add`: `/book/-` | `[-1]` |
| Где живёт | JSON Patch, JSON Schema `$ref`, OpenAPI, ProblemDetails `pointer` в ошибках валидации | Интеграции, маппинги, тесты, Step Functions |

Перевод Normalized Path → Pointer тривиален: `$['store']['book'][0]` ↔ `/store/book/0`. Поэтому типичная связка: **найти JSONPath'ом → изменить JSON Patch'ем по pointer'ам найденных узлов**.

### JSON Patch в .NET

```json
[
  { "op": "test",    "path": "/version", "value": 3 },
  { "op": "replace", "path": "/store/bicycle/price", "value": 349 },
  { "op": "remove",  "path": "/store/book/0/isbn" },
  { "op": "add",     "path": "/store/book/-", "value": { "title": "New" } }
]
```

- `Microsoft.AspNetCore.JsonPatch` — классика на **Newtonsoft** (`JsonPatchDocument<T>`, `AddNewtonsoftJson()`).
- В **.NET 10** появился вариант на System.Text.Json: пакет `Microsoft.AspNetCore.JsonPatch.SystemTextJson` — для нового кода без Newtonsoft.
- json-everything: **JsonPointer.Net** и **JsonPatch.Net** — для STJ и для произвольных `JsonNode`.
- `test` — оптимистичная блокировка: если значение не совпало, весь патч откатывается.

### JMESPath, JSONata, jq — кратко

| | JMESPath | JSONata | jq |
|---|---|---|---|
| Сильная сторона | Проекции, CLI-фильтры | Трансформации, агрегации, шаблоны вывода | Shell, пайплайны |
| Пример | ``store.book[?price < `10`].title`` | `store.book[price < 10].title` | `.store.book[] \| select(.price < 10) \| .title` |
| Где встретишь | `aws ... --query`, `az ... --query` | AWS Step Functions, Node-RED, iPaaS | CI-скрипты, логи |
| .NET | `JmesPath.Net` | `Jsonata.Net.Native` | — (CLI) |

> [!tip] Lead-угол
> Если пользователи/конфиг должны **строить новый JSON** (маппинг «поле партнёра → наш DTO» с вычислениями), JSONPath-на-каждое-поле быстро превращается в самописный язык. Это сигнал посмотреть на JSONata или на явный C#-маппер с планом версионирования.

## Практика (C#)

Найти узлы JSONPath'ом и превратить их в JSON Patch:

```csharp
static string ToPointer(string normalizedPath) =>
    "/" + string.Join("/",
        Regex.Matches(normalizedPath, @"\['((?:[^'\\]|\\.)*)'\]|\[(\d+)\]")
             .Select(m => m.Groups[1].Success
                 ? Regex.Unescape(m.Groups[1].Value).Replace("~", "~0").Replace("/", "~1")
                 : m.Groups[2].Value));

var doc = JsonNode.Parse(json)!;
var ops = JsonPath.Parse("$..isbn").Evaluate(doc).Matches!
    .Select(m => new { op = "remove", path = ToPointer(m.Location!.ToString()) });

Console.WriteLine(JsonSerializer.Serialize(ops));
// [{"op":"remove","path":"/store/book/2/isbn"},{"op":"remove","path":"/store/book/3/isbn"}]
```

> [!note] `Regex.Unescape` — упрощение
> Для учебного примера достаточно; в проде экранирование Normalized Path лучше разбирать по RFC (или использовать сегменты пути из API библиотеки).

## Грабли

> [!warning] Удаление элементов массива по найденным индексам
> Патч `remove /book/1`, затем `remove /book/2` — после первой операции индексы сдвинулись. Удаляй с **конца** (сортируй индексы по убыванию) или используй `test` перед каждой операцией.

> [!warning] `~` и `/` в ключах
> Ключ `a/b` в Pointer — `/a~1b`. Забыл экранирование — патч ушёл не в то поле или упал.

> [!warning] JMESPath ≠ JSONPath
> Похожий синтаксис фильтров (``[?price < `10`]``), но литералы в обратных кавычках и нет `$`. Выражение из `aws --query` не вставить в JSONPath-движок.

## Самопроверка

> [!question]- Почему JSON Patch использует Pointer, а не JSONPath?
> Патч должен адресовать **ровно один** узел детерминированно. JSONPath может вернуть 0..N узлов, и результат зависит от данных — для операции изменения это неоднозначно.

> [!question]- Как записать pointer к ключу `a/b` внутри `data`?
> `/data/a~1b`.

> [!question]- Чем JSON Merge Patch отличается от JSON Patch?
> Merge Patch — частичный объект «вот новые значения», `null` удаляет поле; не умеет точечно менять элементы массива и не различает «установить null» и «удалить». JSON Patch — явный список операций.

> [!question]- Где ты уже пользовался JMESPath, возможно не зная этого?
> В `--query` у AWS CLI и Azure CLI.

## Задание

- [ ] Написать `PATCH /orders/{id}` в Minimal API с JSON Patch на STJ (.NET 10) и операцией `test` для проверки версии.
- [ ] Переписать один запрос из `aws ... --query` (JMESPath) на JSONPath и сравнить читаемость.
