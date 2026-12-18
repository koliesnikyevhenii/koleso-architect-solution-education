[[00 — Оглавление|Оглавление]] · Следующий: [[02 — HTTP2 и multiplexing]]

# Урок 1 — Protocol Buffers и бинарная сериализация

> [!summary] Коротко
> **Protocol Buffers (protobuf)** — язык контрактов (`.proto`) + компактный бинарный формат. По проводу летят не имена полей, а **field number + wire type + значение**. Отсюда три следствия: сообщения в 3–10 раз меньше JSON, сериализация быстрее и без reflection, а **номер поля — это и есть контракт**: его нельзя менять и переиспользовать.

## Цель

Читать и писать `.proto`, понимать, как сообщение превращается в байты, знать особенности маппинга protobuf ↔ C# (nullable, decimal, DateTime, коллекции) и подключить кодогенерацию в .NET-проект.

## Термины

- **`.proto` / IDL** — файл с `message`, `enum`, `service`; из него `Grpc.Tools` генерирует C#.
- **Field number (tag)** — число `= 1`, `= 2`… уникально внутри message; 1–15 кодируются одним байтом.
- **Wire type** — 3 бита в заголовке поля: `0` VARINT, `1` I64, `2` LEN (строки, bytes, вложенные message, packed repeated), `5` I32 (`3`/`4` — устаревшие groups).
- **Varint** — целое переменной длины: 7 бит данных на байт, старший бит = «дальше ещё байт».
- **ZigZag** — кодирование `sint32/sint64`, чтобы `-1` занимал 1 байт, а не 10.
- **Default value** — в proto3 поле со значением по умолчанию (0, "", false, пустой список) **не сериализуется**.
- **Field presence** — можно ли отличить «не задано» от «задано дефолтом» (`optional`, wrapper types, message-поля).
- **Well-Known Types (WKT)** — `google.protobuf.Timestamp`, `Duration`, `Empty`, `Any`, `Struct`, wrappers (`Int32Value`…).
- **Editions** — новый механизм вместо `syntax = "proto2/proto3"` (`edition = "2023"`): поведение задаётся features. В .NET-мире основной пока proto3.

## Теория

### Как сообщение становится байтами

```proto
message Telemetry {
  string robot_id = 1;    // "r7"
  int32  battery  = 2;    // 87
}
```

```
0A 02 72 37   ← поле 1: tag = (1 << 3) | 2(LEN) = 0x0A, длина 2, "r7"
10 57         ← поле 2: tag = (2 << 3) | 0(VARINT) = 0x10, 87 = 0x57
```

6 байт против `{"robotId":"r7","battery":87}` = 29 байт. Имён полей на проводе нет — их знает только сгенерированный код.

```mermaid
flowchart LR
    P[.proto] -->|protoc + Grpc.Tools| G[C# классы: Telemetry, RobotServiceBase, RobotServiceClient]
    G --> S[Serialize: tag+value, без reflection]
    S --> W[байты на проводе]
    W --> D[Parse на другой стороне: неизвестные поля сохраняются как unknown fields]
```

### Почему это быстро

- Нет парсинга текста, экранирования и чисел в виде строк.
- Сгенерированный код — прямые `WriteTag/WriteInt32`, никакого reflection (Native AOT-friendly).
- Парсер пропускает **неизвестные поля** по wire type — старый клиент не падает на новом сообщении (основа версионирования, урок 12).

### Скалярные типы → C#

| proto | C# | Заметка |
|---|---|---|
| `int32` / `int64` | `int` / `long` | Отрицательные числа = 10 байт! Для знаковых — `sint32/sint64` |
| `uint32` / `uint64` | `uint` / `ulong` | |
| `sint32` / `sint64` | `int` / `long` | ZigZag — для часто отрицательных |
| `fixed32` / `fixed64` | `uint` / `ulong` | Всегда 4/8 байт — для больших чисел/хэшей |
| `double` / `float` | `double` / `float` | |
| `bool` | `bool` | |
| `string` | `string` | UTF-8, никогда не `null` (по умолчанию `""`) |
| `bytes` | `ByteString` | Иммутабельный; `UnsafeByteOperations.UnsafeWrap` — без копии |
| `repeated T` | `RepeatedField<T>` | Get-only свойство, `.Add/.AddRange` |
| `map<K,V>` | `MapField<K,V>` | |
| `google.protobuf.Timestamp` | `Timestamp` | `.ToDateTime()`, `Timestamp.FromDateTime(utc)` |
| `google.protobuf.Duration` | `Duration` | `.ToTimeSpan()` |
| `google.protobuf.Int32Value` | `int?` | Wrapper → nullable в C# |

### Чего в protobuf нет

- **`decimal`** — нет. Деньги: `int64 units` + `int32 nanos` (паттерн `google.type.Money`) или строка/копейки.
- **`DateTime` без зоны** — `Timestamp` это UTC; `FromDateTime` бросит исключение на `Kind != Utc`.
- **`null` для скаляров** — только через `optional` (генерирует `HasX` / `ClearX()`) или wrappers.
- **Наследование** — нет; вместо него `oneof` (discriminated union) или `Any`.

## Практика

### Контракт лабы Fleet

`Fleet.Contracts/Protos/fleet/v1/robot.proto`:

```proto
syntax = "proto3";

package fleet.v1;
option csharp_namespace = "Fleet.Contracts.V1";

import "google/protobuf/timestamp.proto";
import "google/protobuf/wrappers.proto";

service RobotService {
  rpc GetRobot (GetRobotRequest) returns (Robot);                       // урок 3
  rpc WatchTelemetry (WatchTelemetryRequest) returns (stream Telemetry); // урок 4
  rpc UploadTelemetry (stream Telemetry) returns (UploadSummary);       // урок 5
  rpc Teleop (stream TeleopCommand) returns (stream TeleopAck);         // урок 6
}

message GetRobotRequest { string robot_id = 1; }

message Robot {
  string robot_id = 1;
  string name = 2;
  RobotStatus status = 3;
  google.protobuf.Int32Value max_speed_cm_s = 4; // nullable в C#
  repeated string tags = 5;
}

enum RobotStatus {
  ROBOT_STATUS_UNSPECIFIED = 0; // нулевое значение обязательно и = «не задано»
  ROBOT_STATUS_IDLE = 1;
  ROBOT_STATUS_MOVING = 2;
  ROBOT_STATUS_FAULT = 3;
}

message Telemetry {
  string robot_id = 1;
  google.protobuf.Timestamp at = 2;
  sint32 battery_delta = 3;       // может быть отрицательным
  double lat = 4;
  double lon = 5;
  optional double temperature_c = 6; // presence: HasTemperatureC
  oneof payload {
    Fault fault = 10;
    Heartbeat heartbeat = 11;
  }
}

message Fault { string code = 1; string message = 2; }
message Heartbeat {}

message WatchTelemetryRequest { repeated string robot_ids = 1; }
message UploadSummary { int32 accepted = 1; int32 rejected = 2; }

message TeleopCommand { string robot_id = 1; sint32 left = 2; sint32 right = 3; uint64 seq = 4; }
message TeleopAck { uint64 seq = 1; bool applied = 2; string reason = 3; }
```

### Подключение кодогенерации

```xml
<!-- Fleet.Contracts.csproj -->
<ItemGroup>
  <PackageReference Include="Google.Protobuf" Version="3.*" />
  <PackageReference Include="Grpc.Net.Client" Version="2.*" />
  <PackageReference Include="Grpc.Tools" Version="2.*" PrivateAssets="All" />
</ItemGroup>
<ItemGroup>
  <!-- Both = и базовый класс сервера, и клиент. Сервер-проект может ссылаться с GrpcServices="Server" -->
  <Protobuf Include="Protos\fleet\v1\*.proto" ProtoRoot="Protos" GrpcServices="Both" />
</ItemGroup>
```

> [!tip] Где держать контракты
> Вариант 1 — отдельный проект/NuGet `Fleet.Contracts` (типобезопасно, версия пакета = версия контракта). Вариант 2 — `.proto` в отдельном git-репозитории + `buf` (урок 12), каждый сервис генерирует сам. Для мультиязычной команды (Python-сервис, Go-ingest) — вариант 2.

### Работа с сгенерированными типами

```csharp
var t = new Telemetry
{
    RobotId = "r7",
    At = Timestamp.FromDateTime(DateTime.UtcNow),
    BatteryDelta = -3,
    Lat = 50.45, Lon = 30.52,
    Heartbeat = new Heartbeat()             // oneof: выставит PayloadCase = Heartbeat
};
t.TemperatureC = 41.5;                      // optional → HasTemperatureC == true

byte[] bytes = t.ToByteArray();             // ~40 байт
var back = Telemetry.Parser.ParseFrom(bytes);

switch (back.PayloadCase)
{
    case Telemetry.PayloadOneofCase.Fault:     Console.WriteLine(back.Fault.Code); break;
    case Telemetry.PayloadOneofCase.Heartbeat: break;
    case Telemetry.PayloadOneofCase.None:      break;
}

// JSON-представление (для логов/отладки), имена в lowerCamelCase
string json = JsonFormatter.Default.Format(back);
```

### Замер: protobuf vs System.Text.Json

```csharp
[MemoryDiagnoser]
public class SerBench
{
    private readonly Telemetry _pb = /* ... */;
    private readonly TelemetryDto _dto = /* тот же набор полей */;

    [Benchmark] public byte[] Protobuf() => _pb.ToByteArray();
    [Benchmark] public byte[] Stj() => JsonSerializer.SerializeToUtf8Bytes(_dto, AppJsonContext.Default.TelemetryDto);
}
```

Ожидаемая картина: protobuf меньше по размеру в несколько раз; по скорости разрыв с source-generated STJ меньше, чем пишут в маркетинге (~1.5–3×), — главная выгода в **размере и контракте**, а не только в CPU.

## Грабли

> [!warning] Переиспользование или смена field number
> Удалили поле `5`, потом добавили новое с номером `5` другого типа → старые клиенты прочитают мусор или упадут. Удалённые номера и имена — в `reserved 5; reserved "tags";`.

> [!warning] `int32` для отрицательных
> `int32 = -1` кодируется 10 байтами (sign extension до 64 бит). Для дельт, координат в целых — `sint32`.

> [!warning] «Почему пришёл 0, я же не присылал?»
> В proto3 скаляр без `optional` не отличает «0» от «не задано». Для PATCH-подобных операций — `optional`, wrappers или `google.protobuf.FieldMask`.

> [!warning] `string` никогда не null
> `robot.Name = null` → `ArgumentNullException`. Маппинг из EF-сущностей: `Name = entity.Name ?? ""`.

> [!warning] Enum без `_UNSPECIFIED = 0`
> Первый элемент enum — дефолт. Если это `ROBOT_STATUS_IDLE`, то «не прислали статус» = «робот простаивает». Всегда нулевой `*_UNSPECIFIED`, префикс с именем enum (в proto enum-значения глобальны в пакете).

> [!tip] .NET-аналогия
> `.proto` ≈ OpenAPI-контракт + source generator в одном флаконе. `RepeatedField<T>` ≈ get-only `List<T>`, `oneof` ≈ discriminated union, `optional` ≈ `Nullable<T>` с `HasValue`.

## 💡 Архитектор-угол

- Контракт `.proto` — **публичный API**, даже если он «внутренний». Его ревьюят как схему БД: номера полей, `reserved`, `_UNSPECIFIED`, пакет с версией `fleet.v1`.
- Protobuf не самоописываемый: без `.proto` дамп байт не прочитать. Для логов/аудита/хранения пишите JSON-представление или храните схему рядом (Schema Registry, `buf` BSR).
- Protobuf как формат хранения/шины (Kafka, RabbitMQ) — нормальная практика; правила совместимости те же.

## Самопроверка

> [!question]- Что летит по проводу для поля `string name = 2;` со значением `"Bob"`?
> `12 03 42 6F 62`: tag `(2<<3)|2 = 0x12`, длина 3, UTF-8 байты. Имени `name` на проводе нет.

> [!question]- Почему номера 1–15 «дороже» остальных?
> Они помещаются в однобайтовый tag (4 бита номера + 3 бита wire type + бит продолжения). Их отдают под самые частые поля.

> [!question]- Клиент v1 получил сообщение с полем `= 12`, которого нет в его `.proto`. Что будет?
> Ничего страшного: парсер по wire type знает длину, пропустит поле и сохранит в unknown fields (при пересылке дальше оно не потеряется).

> [!question]- Как передать сумму 199.99 USD?
> Не `double`. `int64 units = 199; int32 nanos = 990000000;` + `string currency_code`, или целые центы `int64 amount_minor = 19999`.

> [!question]- Чем `optional int32 x` отличается от `google.protobuf.Int32Value x`?
> Оба дают presence. `optional` — нативно, генерирует `HasX/ClearX` и тип `int`; wrapper — это вложенное сообщение, в C# мапится в `int?`, чуть дороже по байтам. Для нового кода чаще `optional`.

## Задание

- [ ] Создать `Fleet.Contracts` с `robot.proto` выше, собрать, посмотреть сгенерированные файлы в `obj/`.
- [ ] Сериализовать один `Telemetry`, вывести байты в hex и вручную разобрать первые 3 поля.
- [ ] BenchmarkDotNet: protobuf vs STJ source-gen — размер и время для 1 и 10 000 сообщений.
- [ ] Добавить `reserved` для выдуманного «удалённого» поля и убедиться, что компилятор не даёт его переиспользовать.
