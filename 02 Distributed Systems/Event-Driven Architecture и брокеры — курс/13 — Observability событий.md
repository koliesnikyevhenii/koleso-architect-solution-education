[[12 — MQTT для IoT и мост в AMQP|← Урок 12]] · [[00 — Оглавление|Оглавление]] · Следующий: [[14 — Выбор брокера и ADR]]

# Урок 13 — Observability событий

> [!summary] Коротко
> Когда в синхронной системе что-то тормозит, ты открываешь трейс и видишь цепочку: запрос пришёл сюда, вызвал то, ждал вот здесь. Трейс строится сам: HTTP-клиент передаёт заголовок `traceparent`, сервер его подхватывает.
>
> В событийной системе так не работает. Брокер — это «чёрный ящик»: сообщение кладут в очередь или топик, а забирают его потом, другим процессом, иногда через минуты. Если номер трейса не положить в **заголовки сообщения** и не достать на стороне получателя, трейс **обрывается на каждом брокере**. Тогда на вопрос «где застряло событие?» никто не ответит.
>
> Вторая особенность — другие метрики. Время ответа API здесь почти ничего не говорит: API ответил за 50 мс, а письмо покупателю ушло через 40 минут. Главные метрики событийного потока — **отставание потребителя во времени**, **возраст самого старого сообщения**, **сквозная задержка события** (от момента, когда оно случилось, до обработки), **размер DLQ**, **частота повторов** и **хвост outbox**.
>
> Стандарт для этого есть — OpenTelemetry: формат W3C Trace Context и соглашения об именах атрибутов для сообщений (на 2026-12 они ещё в статусе *Development*). Но для брокеров в .NET половину инструментирования придётся написать или хотя бы проверить самому.

## Цель

После урока ты сможешь:

1. Объяснить, почему трейс рвётся на брокере, и починить это: передать контекст через заголовки сообщения и через outbox.
2. Решить, когда связывать span'ы отношением «родитель — потомок», а когда — ссылкой (span link).
3. Получить в Aspire Dashboard / Jaeger один сквозной трейс «`POST /orders` → outbox → relay → Kafka → Analytics» и трейс «устройство → MQTT → RabbitMQ → Ingest».
4. Выбрать метрики событийного потока и объяснить, почему отставание в сообщениях — плохая основа для алерта.
5. Сформулировать SLO событийного потока («событие X обработано потребителем Y за N секунд в 99% случаев») и повесить на него алерты.
6. Не взорвать хранилище метрик и не утечь персональными данными через baggage.

## Где мы в курсе и зачем этот урок

За 12 уроков Shop оброс брокерами:

- **Урок 2.** RabbitMQ с quorum-очередями: команды (`payments.requests`) и рабочие очереди (отправка писем).
- **Урок 3.** Kafka-топик `orders.v1` (ключ `orderId`, 6 партиций): заказы читают Analytics, Notifications и новая команда Loyalty.
- **Урок 6.** Outbox у издателя и inbox у получателя: ничего не теряется и не задваивается.
- **Уроки 7–8.** Порядок событий по ключу, конверт CloudEvents, schema registry.
- **Урок 11.** DLQ, лестница повторов и инструмент `tools/Replay`.
- **Урок 12.** Датчики «умного склада»: MQTT → RabbitMQ → Telemetry.Ingest → бизнес-событие о перегреве холодильной зоны в Kafka.

Всё это работает — пока работает. И вот Чёрная пятница. Служба поддержки пишет: «Покупатели жалуются, что письмо "заказ подтверждён" приходит через 40 минут». Дашборд HTTP зелёный: `POST /orders` отвечает за 60 мс, ошибок нет. А событие идёт через outbox, relay, Kafka, Notifications, очередь писем в RabbitMQ и почтовый воркер. **Где оно застряло?** Без сквозного трейса и правильных метрик ответ ищут час, открывая логи пяти сервисов по очереди. Этот урок даёт инструменты, чтобы ответить за минуту — а лучше узнать о проблеме из алерта раньше поддержки.

| Результат урока | Где используется |
|---|---|
| Обёртка `KafkaTracing` (inject/extract `traceparent`) | Все Kafka-сервисы EventLab; итоговый проект — урок 15 (NFR 8) |
| Колонка `trace_parent` в outbox | Relay продолжает трейс API — урок 15 |
| Метрики e2e latency, outbox backlog, DLQ size, lag во времени | Chaos-сценарий C3 «Analytics остановлен на 10 минут» — урок 15 |
| Формулировка SLO событийного потока | Раздел «Fitness functions» в ADR о брокерах — урок 14 |
| Дашборд потока на интеграцию | Защита решения и README итогового проекта — урок 15 |

## Термины

- **Трейс (trace)** — история одной операции через все сервисы. Например, «покупатель оформил заказ №123»: от HTTP-запроса до записи в аналитику. Состоит из span'ов.
- **Span** — один шаг внутри трейса со своим временем начала и конца: «INSERT в orders», «публикация в `orders.v1`», «обработка в Analytics». У span'а может быть родитель — так строится дерево.
- **`traceparent`** — заголовок формата W3C Trace Context, в котором едет «паспорт» трейса: версия, идентификатор трейса (32 hex-символа), идентификатор родительского span'а (16 hex) и флаги. Пример: `00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01`. Рядом может быть `tracestate` — данные конкретных вендоров.
- **Context propagation (передача контекста)** — перенос `traceparent`/`tracestate`/baggage через границу процесса. В HTTP это делает `HttpClient` автоматически, в брокерах — либо библиотека, либо ты сам через заголовки сообщения.
- **Span kind (вид span'а)** — тип шага: `Server`/`Client` для синхронных вызовов, `Producer` для отправки сообщения, `Consumer` для его получения и обработки, `Internal` для внутренних шагов. По виду бэкенд трейсинга понимает, как рисовать связь.
- **Span link (ссылка)** — связь span'а с другим трейсом **без** отношения «родитель — потомок». Нужна, когда у шага несколько «причин» (пачка из 100 сообщений) или когда связать в одно дерево нельзя (сага длиной в часы).
- **Baggage** — пары «ключ = значение», которые едут вместе с контекстом во все следующие вызовы и сообщения: например, `tenant=shop-eu`. Удобно и опасно: baggage видят все, включая внешние системы.
- **Consumer lag (отставание потребителя)** — насколько потребитель отстал от головы лога или очереди. Бывает **в сообщениях** («в `orders.v1` у Analytics 50 000 непрочитанных») и **во времени** («Analytics обрабатывает события, случившиеся 4 минуты назад»).
- **Возраст самого старого сообщения (age of oldest message)** — сколько ждёт сообщение, которое лежит в очереди дольше всех. В SQS есть готовая метрика `ApproximateAgeOfOldestMessage`.
- **End-to-end latency (сквозная задержка)** — `now - event.time` в момент обработки: сколько событие шло через всю систему. Для письма «заказ подтверждён» это время от подтверждения заказа до отправки письма.
- **Outbox backlog (хвост outbox)** — сколько строк в outbox ещё не опубликовано. Растёт — значит relay стоит или не успевает.
- **Messaging semantic conventions** — договорённости OpenTelemetry об именах атрибутов для сообщений: `messaging.system`, `messaging.destination.name`, `messaging.operation.type`, `messaging.consumer.group.name`, `messaging.message.id` ⚠️ (статус *Development* — имена могут меняться).
- **Кардинальность (cardinality)** — сколько разных значений у атрибута метрики. `event.type` — десяток значений, нормально. `orderId` — миллионы, и каждая комбинация становится отдельным временным рядом в хранилище.
- **SLO (service level objective)** — целевое значение метрики, о котором договорились: «99% писем "заказ подтверждён" уходят в течение 60 секунд после подтверждения».

## Теория

### 1. История: письмо через 40 минут

Вернёмся к Чёрной пятнице. Путь события «заказ подтверждён» до письма покупателю в Shop выглядит так:

```mermaid
flowchart LR
    API[Orders.Api<br/>POST /orders] --> OB[(outbox<br/>orders)]
    OB --> REL[Orders.Relay]
    REL --> K[[Kafka orders.v1]]
    K --> N[Notifications]
    N --> Q[[RabbitMQ<br/>email.send]]
    Q --> W[Email worker]
    W --> P[Почтовый провайдер]
```

Семь участков, и задержка может накопиться на любом:

- relay упал и не публикует — растёт хвост outbox;
- Notifications не успевает — растёт отставание в `orders.v1`;
- почтовый воркер упёрся в лимит провайдера — растёт очередь `email.send`;
- одно битое сообщение застряло — растёт DLQ, а за ним стоят остальные (урок 11).

Дежурный видит только зелёный HTTP-дашборд: API же ответил за 60 мс. Чтобы найти узкое место, ему нужны две вещи: **трейс одного конкретного события** через все семь участков и **метрики каждого участка** во времени. Дальше разберём обе.

### 2. Почему трейс рвётся на брокере

Аналогия — посылка с трек-номером. Пока посылка едет по одной службе доставки, ты видишь каждый этап: принята, на сортировке, у курьера. Но если на сортировочном центре коробку переложили в другую, а наклейку с трек-номером не переклеили, — отслеживание обрывается. Дальше посылка едет, но связать её с твоим заказом уже нельзя.

В .NET «трек-номер» живёт в памяти процесса: `Activity.Current`. В HTTP его переклеивают автоматически: `HttpClient` пишет `traceparent` в заголовок запроса, ASP.NET Core на другой стороне читает его и продолжает тот же трейс. Брокер же про трейсинг ничего не знает: он хранит байты сообщения и его заголовки. Если producer не положил `traceparent` в заголовки, consumer начнёт **новый** трейс, никак не связанный с запросом покупателя.

Отсюда правило: **на каждой границе «процесс → брокер → процесс» контекст надо явно положить в заголовки (inject) и явно достать (extract)**. Для Kafka в .NET это часто делаешь сам, для RabbitMQ.Client 7 и Azure Service Bus это уже умеет библиотека (раздел 6).

И ещё одна граница, о которой забывают, — **outbox**. Между HTTP-запросом и публикацией в Kafka лежит таблица в базе. Запрос записал строку и ответил покупателю, а relay забрал строку через секунду в фоновом цикле. В памяти relay никакого `Activity.Current` от того запроса нет. Если не сохранить `traceparent` **в колонку outbox-строки**, трейс оборвётся на `INSERT outbox`.

### 3. Как выглядит правильный трейс

Если контекст передан на всех границах, трейс заказа выглядит так:

```mermaid
sequenceDiagram
    participant API as Orders.Api
    participant DB as Outbox
    participant R as Relay
    participant K as Kafka
    participant A as Analytics
    Note over API: span: POST /orders (server)
    API->>DB: INSERT order + outbox(traceparent)
    Note over R: span: outbox publish (producer)<br/>link → trace POST /orders
    R->>K: produce, headers: traceparent
    Note over A: span: orders.v1 process (consumer)<br/>parent = producer span
    K->>A: consume
    A->>A: span: DB upsert (client)
```

Прочитаем его по шагам:

1. **`POST /orders` (Server).** Обычный HTTP-span, его создаёт ASP.NET Core. Внутри — `INSERT` заказа и outbox-строки в одной транзакции (урок 6). В outbox-строку кладётся текущий `traceparent`.
2. **`outbox publish` (Producer).** Relay читает строку, восстанавливает из неё контекст и создаёт producer-span. Он связан с трейсом API — родителем или ссылкой (об этом выборе ниже).
3. **`produce` в Kafka.** Relay кладёт в заголовки Kafka-сообщения уже **свой** `traceparent` — идентификатор producer-span'а.
4. **`orders.v1 process` (Consumer).** Analytics достаёт `traceparent` из заголовков и делает producer-span своим родителем.
5. **`DB upsert` (Client).** Внутренние шаги обработки — потомки consumer-span'а.

В Aspire Dashboard это одна горизонтальная «лестница»: видно, что от `INSERT` до `produce` прошло 800 мс (relay опрашивает outbox раз в секунду), а от `produce` до `process` — 4 минуты. Значит, проблема — не relay, а отставание Analytics. Ровно этот ответ искал дежурный.

### 4. Родитель или ссылка

Отношение «родитель — потомок» — как родословная: у каждого ровно один родитель. Ссылка — как «см. также» в энциклопедии: «эта статья связана с теми тремя», но не происходит от них.

Когда что выбирать:

- **Одно сообщение → одна обработка.** Родитель из заголовка. Получается один непрерывный трейс — самый удобный случай.
- **Relay публикует пачку из outbox.** На каждое сообщение — свой producer-span, а его родитель — сохранённый в строке `traceparent` (или ссылка на него). Если сделать один span «опубликовал 50 строк» без связи с запросами, трейсы API оборвутся на `INSERT outbox`.
- **Пачка при чтении (batch consume).** Analytics забирает 100 сообщений и пишет их одной транзакцией. У span'а может быть только один родитель, а «причин» сто. Поэтому — один process-span и **100 ссылок** на контексты сообщений.
- **Долгая сага.** Заказ ждёт оплату 30 минут, потом отгрузку двое суток. Если сделать всё одним трейсом, получится трейс длиной в двое суток: бэкенд его обрежет, а UI не покажет. Поэтому шаги саги связывают ссылками — каждый шаг отдельный трейс.

Сведём в таблицу. Колонка «Почему» — главная: правило запоминается через причину.

| Ситуация | Parent или link | Почему |
|---|---|---|
| 1 сообщение → 1 обработка | Parent (из заголовка) | Один непрерывный трейс — удобно |
| Outbox relay публикует пачку | Producer span на сообщение с **parent = сохранённый traceparent** или link | Иначе трейс API обрывается на `INSERT outbox` |
| Batch consume (100 сообщений) | Один process span + **links** на 100 контекстов | У span'а только один parent |
| Долгая сага (часы) | Links между шагами | Трейс на часы — плохо для хранения и UI |

Replay из урока 11 — тоже случай для ссылки: событие недельной давности, переигранное сегодня, не должно «прирастать» к трейсу недельной давности.

### 5. Метрики событийного потока: почему не latency API

Трейс отвечает на вопрос «что случилось с **этим** событием». Метрики отвечают на «что происходит с потоком **вообще**» и будят дежурного раньше поддержки.

Аналогия — доставка пиццы. Ресторан может мерить, как быстро оператор принимает заказ по телефону (это latency API). Но клиенту важно, через сколько пицца у двери. Если кухня завалена, оператор всё так же быстро отвечает «заказ принят» — а пицца приедет через два часа. Для событий «кухня» — это очереди, топики и потребители, и мерить надо их.

**Почему отставание в сообщениях обманывает.** «Lag 50 000» — это много или мало? Посчитаем на Shop:

- В пик Чёрной пятницы в `orders.v1` пишется около 1 500 событий в секунду. 50 000 непрочитанных — это примерно **33 секунды** отставания. Неприятно, но в SLO письма (60 с) укладываемся.
- Ночью поток — пара событий в секунду. Те же 50 000 — это почти **7 часов** отставания. Катастрофа.

Одно и то же число, противоположные выводы. Поэтому алерты строят на **времени**: отставание в секундах, возраст самого старого сообщения, сквозная задержка события. А отставание в сообщениях оставляют как вспомогательную метрику для поиска причины.

Теперь полный набор. Колонка «Источник» — откуда взять значение в разных брокерах; колонка «Алерт» — когда будить человека.

| Метрика | Источник | Алерт |
|---|---|---|
| **Consumer lag** (сообщения / секунды) | Kafka: `kafka-consumer-groups` / exporter; RabbitMQ: `messages_ready`; ASB: `ActiveMessages`; SQS: `ApproximateNumberOfMessagesVisible` | Lag растёт N минут подряд |
| **Возраст старейшего сообщения** | SQS: `ApproximateAgeOfOldestMessage`; своя метрика `now - event.time` | > SLO доставки |
| **End-to-end latency** (p50/p99) | Histogram в consumer'е: `now - ce.time` | p99 > SLO |
| **Processing duration / rate / errors** | OTel histogram на process span | RED по consumer'у |
| **Retry / redelivery rate** | Счётчик попыток, `redelivered` флаг | > X% |
| **DLQ size / age** | Брокер | > 0 для критичных |
| **Outbox backlog** | `SELECT count(*) WHERE published_at IS NULL` | Растёт → relay стоит |
| **Publish confirm failures** | Счётчик в publisher | > 0 |

Как читать эту таблицу на нашей истории про письма:

- **Outbox backlog** растёт → relay стоит или не успевает (участок 2).
- **E2E latency в Notifications** растёт, а backlog нет → отстаёт Notifications (участок 4).
- **Очередь `email.send`** растёт, а **retry rate** почтового воркера высокий → провайдер отвечает 429 (участок 6, и это тема курса Resilience).
- **DLQ > 0** в критичной очереди → есть poison message (урок 11).

RED — это три метрики любого обработчика: **R**ate (сколько в секунду), **E**rrors (сколько с ошибкой), **D**uration (сколько длится). Для consumer'а они так же полезны, как для HTTP-эндпоинта.

### 6. Что уже инструментировано, а что придётся писать

Хорошая новость: часть клиентов брокеров уже создаёт span'ы и передаёт контекст. Плохая: не все, и иногда это включается флагом. Перед тем как писать свою обёртку, проверь свою версию библиотеки ⚠️.

| Библиотека | Трейсинг |
|---|---|
| `RabbitMQ.Client` 7.x | Встроенный `ActivitySource` (`RabbitMQ.Client.Publisher` / `.Subscriber`), propagation через заголовки; пакет `RabbitMQ.Client.OpenTelemetry` ⚠️ |
| `Confluent.Kafka` | Встроенного нет; contrib-инструментация `OpenTelemetry.Instrumentation.ConfluentKafka` (pre-release) или своя обёртка ⚠️ |
| `Azure.Messaging.ServiceBus` | `ActivitySource` `Azure.Messaging.ServiceBus.*`, включается флагом `Azure.Experimental.EnableActivitySource` ⚠️ |
| AWS SDK | Инструментация `OpenTelemetry.Instrumentation.AWS`; для SQS propagation через message attributes ⚠️ |
| MassTransit | `AddSource("MassTransit")` + метрики `AddMeter("MassTransit")` |

Для Shop это значит: RabbitMQ-участки (команды в Payments, очередь писем) дадут span'ы почти бесплатно, а Kafka-участок (`orders.v1`) — наш. Его мы и инструментируем в Практике.

### 7. Участок MQTT: где трейс начинается

Датчик в холодильной зоне склада (урок 12) — это ESP32 с несколькими сотнями килобайт памяти. Технически он может передать `traceparent` в user properties MQTT 5, но для каждого замера раз в 5 секунд это лишние байты, лишний код и лишняя батарея. Поэтому трейс телеметрии **начинается на Telemetry.Ingest**:

- в атрибуты span'а кладутся `deviceId` и `seq` — по ним можно найти конкретный замер;
- сквозная задержка считается от поля `ts`, которое ставит само устройство (с поправкой на точность его часов).

Это нормальный компромисс: на краю системы трейс не нужен, а время доставки всё равно измеряется.

### 8. SLO событийного потока

Для HTTP SLO звучит как «99% запросов быстрее 300 мс». Для событий меряют путь, а не ответ: **«событие X обработано потребителем Y за N секунд в 99% случаев»**. Для Shop:

- «99% событий `OrderConfirmed` приводят к отправленному письму за 60 с»;
- «99% событий `orders.v1` попадают в Analytics за 5 с» (дашборд продаж в Чёрную пятницу смотрят в реальном времени);
- «99% замеров холодильной зоны записаны за 10 с, а событие о перегреве — в Kafka за 30 с» (иначе испорченный товар уйдёт покупателю).

Каждое SLO опирается на гистограмму e2e latency у своего потребителя — её мы и добавим. А индикаторы причин (outbox backlog, DLQ, retry rate) получают свои алерты, чтобы дежурный сразу видел, **какой** участок сломан.

## Практика

Инструментируем путь заказа в EventLab: OTel во всех сервисах → обёртка для Kafka → `traceparent` в outbox → обработка в Analytics → метрики → эксперимент с остановкой потребителя.

### Шаг 1. Регистрация OpenTelemetry в каждом сервисе

```csharp
builder.Services.AddOpenTelemetry()
    .WithTracing(t => t
        .AddSource("EventLab.Messaging", "MassTransit", "RabbitMQ.Client.*", "Azure.Messaging.ServiceBus.*")
        .AddAspNetCoreInstrumentation()
        .AddNpgsql())                                  // ⚠️ пакет Npgsql.OpenTelemetry
    .WithMetrics(m => m
        .AddMeter("EventLab.Messaging", "MassTransit")
        .AddRuntimeInstrumentation())
    .UseOtlpExporter();
```

**Что заметить:**

- `AddSource` — это подписка на источники span'ов. Если имя источника не добавлено, его span'ы **молча** не попадут в трейс. Частая причина «у нас RabbitMQ не трейсится» — забытый `RabbitMQ.Client.*`.
- `"EventLab.Messaging"` — наш собственный источник; его создаёт обёртка из шага 2. Одно имя и для span'ов, и для метрик — проще искать.
- `UseOtlpExporter()` отправляет данные в Aspire Dashboard (или Jaeger/Grafana через OTel Collector). В Aspire адрес приходит из переменных окружения сам.

### Шаг 2. Обёртка для Kafka: положить и достать контекст

Универсальный шаблон — работает для любого брокера с заголовками:

```csharp
public static class KafkaTracing
{
    public static readonly ActivitySource Source = new("EventLab.Messaging");
    private static readonly TextMapPropagator Propagator = Propagators.DefaultTextMapPropagator;

    public static Activity? StartProduce(string topic, Message<string, byte[]> msg, ActivityContext? parent = null)
    {
        var act = Source.StartActivity($"{topic} publish", ActivityKind.Producer,
                                       parent ?? Activity.Current?.Context ?? default);
        act?.SetTag("messaging.system", "kafka");
        act?.SetTag("messaging.destination.name", topic);
        act?.SetTag("messaging.operation.type", "send");
        act?.SetTag("messaging.kafka.message.key", msg.Key);

        msg.Headers ??= new Headers();
        Propagator.Inject(new PropagationContext(act?.Context ?? default, Baggage.Current), msg.Headers,
            static (h, key, value) => { h.Remove(key); h.Add(key, Encoding.UTF8.GetBytes(value)); });
        return act;
    }

    public static Activity? StartProcess(ConsumeResult<string, byte[]> cr, string group)
    {
        var ctx = Propagator.Extract(default, cr.Message.Headers,
            static (h, key) => h.TryGetLastBytes(key, out var v) ? [Encoding.UTF8.GetString(v)] : []);
        Baggage.Current = ctx.Baggage;

        var act = Source.StartActivity($"{cr.Topic} process", ActivityKind.Consumer, ctx.ActivityContext);
        act?.SetTag("messaging.system", "kafka");
        act?.SetTag("messaging.destination.name", cr.Topic);
        act?.SetTag("messaging.operation.type", "process");
        act?.SetTag("messaging.consumer.group.name", group);
        act?.SetTag("messaging.destination.partition.id", cr.Partition.Value.ToString());
        act?.SetTag("messaging.kafka.offset", cr.Offset.Value);
        return act;
    }
}
```

**Что заметить:**

- **Inject и Extract — два конца одной наклейки.** `StartProduce` пишет в заголовки `traceparent` (и `tracestate`, `baggage`, если есть) — это «переклеить трек-номер». `StartProcess` читает его и делает producer-span родителем consumer-span'а.
- **В заголовок идёт контекст нового producer-span'а**, а не входящий. Поэтому в трейсе видна отдельная ступенька «publish», и её длительность — время самой отправки.
- **`h.Remove(key)` перед `Add`.** Заголовки Kafka допускают повторы ключа. Если сообщение публикуется повторно (relay упал и перезапустился), без `Remove` в нём окажется два `traceparent`. `TryGetLastBytes` на стороне чтения берёт последний — так безопасно в обе стороны.
- **Атрибуты `messaging.*`** — из semantic conventions ⚠️. По ним бэкенд трейсинга группирует span'ы и рисует топики. Поскольку статус ещё *Development*, дашборды лучше строить на своих стабильных именах метрик (шаг 5), а не на этих атрибутах.
- **`Baggage.Current = ctx.Baggage`** устанавливает baggage для текущего потока выполнения. В цикле consumer'а его надо сбрасывать после каждого сообщения (шаг 4), иначе baggage одного сообщения «перетечёт» в следующее.
- **Если никто не слушает источник**, `StartActivity` вернёт `null`, и все `act?.` просто ничего не сделают. Обёртка безопасна даже без настроенного OTel.

### Шаг 3. `traceparent` в outbox — трейс API продолжается в relay

Запись: в той же транзакции, что и заказ, сохраняем текущий контекст.

```csharp
db.OutboxMessages.Add(new OutboxMessage
{
    Id = Guid.CreateVersion7(),
    Type = "Shop.Orders.OrderSubmitted.v1",
    Key = order.Id.ToString(),
    Payload = payload,
    OccurredAt = clock.GetUtcNow(),
    TraceParent = Activity.Current?.Id,            // "00-<trace-id>-<span-id>-01" или null
    TraceState = Activity.Current?.TraceStateString,
});
await db.SaveChangesAsync(ct);
```

Публикация: relay восстанавливает контекст из строки.

```csharp
var parent = ActivityContext.TryParse(m.TraceParent, m.TraceState, out var pc) ? pc : (ActivityContext?)null;
using var act = KafkaTracing.StartProduce("orders.v1", kafkaMsg, parent);
await producer.ProduceAsync("orders.v1", kafkaMsg, ct);
```

**Что заметить:**

- **`Activity.Current?.Id`** — это и есть строка в формате W3C (по умолчанию в .NET 5+). Колонки `trace_parent`/`trace_state` — обычные `text NULL`.
- **`TryParse` спокойно принимает `null`**: строки, записанные до этой доработки, просто начнут новый трейс, а не уронят relay.
- Здесь выбран **parent**: producer-span становится потомком `POST /orders`, и трейс выглядит непрерывным. Если relay публикует пачку одним span'ом, используй ссылки (`new ActivityLink(pc)`) — раздел 4 Теории.
- В исходном курсе событие называлось `OrderPlaced`; в Shop это `OrderSubmitted` из [[DDD и модульный монолит — курс/07 — Контракты модулей и интеграция|урока 7 курса DDD]] — логическое имя с версией `Shop.Orders.OrderSubmitted.v1`.

### Шаг 4. Обработка в Analytics: span, ошибки, baggage

```csharp
while (!ct.IsCancellationRequested)
{
    var cr = consumer.Consume(ct);
    using var act = KafkaTracing.StartProcess(cr, group: "analytics");
    try
    {
        var evt = Deserialize(cr);                                     // CloudEvents + Protobuf (урок 8)
        await handler.HandleAsync(evt, ct);                            // inbox + upsert (урок 6)
        E2E.Record((DateTimeOffset.UtcNow - evt.OccurredAt).TotalSeconds,
            new("messaging.destination.name", cr.Topic), new("event.type", evt.Type));
        consumer.StoreOffset(cr);
    }
    catch (Exception ex)
    {
        act?.SetStatus(ActivityStatusCode.Error, ex.Message);
        act?.AddException(ex);                                          // ⚠️ .NET 9+; в .NET 8 — AddEvent вручную
        throw;                                                          // дальше — лестница повторов / DLT (урок 11)
    }
    finally
    {
        Baggage.Current = default;                                      // baggage не перетекает в следующее сообщение
    }
}
```

**Что заметить:**

- **Span с ошибкой окрашивается красным** в Aspire/Jaeger. Без `SetStatus` упавшая обработка выглядит в трейсе как успешная — частая причина «трейс есть, а ошибку не видно».
- **E2E latency записывается только после успешной обработки.** Так метрика показывает, когда событие реально дошло до результата, а не когда мы впервые попытались.
- **`StoreOffset` после обработки** — at-least-once из урока 6; трейсинг ничего в этой логике не меняет.

### Шаг 5. Метрики: e2e latency и хвост outbox

```csharp
private static readonly Meter Meter = new("EventLab.Messaging");
private static readonly Histogram<double> E2E =
    Meter.CreateHistogram<double>("eventlab.event.e2e_latency", unit: "s",
        description: "Time from event occurrence to processing");

// в обработчике
E2E.Record((DateTimeOffset.UtcNow - evt.OccurredAt).TotalSeconds,
    new("messaging.destination.name", cr.Topic), new("event.type", "OrderSubmitted"));
```

Хвост outbox — наблюдаемая метрика (gauge). Считать `count(*)` в базе на каждый сбор метрик дорого, поэтому значение обновляет фоновая служба раз в 15 секунд:

```csharp
internal sealed class OutboxStats(IServiceScopeFactory scopes) : BackgroundService
{
    private static long _backlog;
    private static double _oldestAgeSeconds;

    static OutboxStats()
    {
        var meter = new Meter("EventLab.Messaging");
        meter.CreateObservableGauge("eventlab.outbox.backlog", () => Interlocked.Read(ref _backlog), unit: "{message}");
        meter.CreateObservableGauge("eventlab.outbox.oldest_age", () => Volatile.Read(ref _oldestAgeSeconds), unit: "s");
    }

    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        using var timer = new PeriodicTimer(TimeSpan.FromSeconds(15));
        while (await timer.WaitForNextTickAsync(ct))
        {
            await using var scope = scopes.CreateAsyncScope();
            var db = scope.ServiceProvider.GetRequiredService<OrdersDb>();
            var pending = db.OutboxMessages.Where(m => m.PublishedAt == null);
            Interlocked.Exchange(ref _backlog, await pending.LongCountAsync(ct));
            var oldest = await pending.MinAsync(m => (DateTimeOffset?)m.OccurredAt, ct);
            Volatile.Write(ref _oldestAgeSeconds, oldest is null ? 0 : (DateTimeOffset.UtcNow - oldest.Value).TotalSeconds);
        }
    }
}
```

**Что заметить:**

- **Гистограмма, а не среднее.** По гистограмме бэкенд считает p50/p99 — а SLO формулируется именно через p99 (раздел 8).
- **Атрибуты метрики — только с малой кардинальностью:** топик и тип события. Никаких `orderId` и `messaging.message.id` — это в span'ы, не в метрики (Грабли).
- **Два значения про outbox:** сколько строк ждут и сколько ждёт самая старая. Backlog 300 при возрасте 1 с — нормальная работа в пик; backlog 300 при возрасте 10 минут — relay стоит.
- Индекс по `published_at IS NULL` (частичный индекс в PostgreSQL) делает этот запрос дешёвым даже на большой таблице.

### Шаг 6. Алерты на SLO

Конкретный синтаксис зависит от бэкенда (Prometheus/Grafana, Azure Monitor, CloudWatch). Логика одна, запишем её в виде, который легко перенести:

```yaml
# alerts.yaml — логика правил; синтаксис адаптируй под свой бэкенд ⚠️
- name: analytics-e2e-slo
  expr: histogram_quantile(0.99, rate(eventlab_event_e2e_latency_seconds_bucket{messaging_destination_name="orders.v1"}[5m])) > 5
  for: 5m
  severity: page
- name: outbox-stuck
  expr: eventlab_outbox_oldest_age_seconds > 120
  for: 2m
  severity: page
- name: orders-dlq-not-empty
  expr: kafka_topic_messages{topic="orders.v1.dlt"} > 0
  severity: ticket
```

**Что заметить:**

- **`for: 5m`** — алерт срабатывает, только если условие держится 5 минут. Иначе кратковременный всплеск в пик разбудит дежурного зря.
- **Разная срочность:** нарушение SLO и застрявший relay — разбудить (`page`); непустая DLQ — завести задачу (`ticket`) и разобрать по runbook урока 11.
- Имена метрик в Prometheus получаются из OTel-имён заменой точек на подчёркивания и добавлением единиц ⚠️ — сверь с тем, что реально видишь в бэкенде.

### Шаг 7. Эксперимент: остановить потребителя

Останови Analytics на 5 минут при работающем генераторе заказов и смотри на дашборд:

1. Отставание `analytics` в `orders.v1` растёт линейно.
2. E2E latency новых событий не записывается (потребитель стоит), а после старта первые обработанные события показывают задержку около 5 минут.
3. Алерт `analytics-e2e-slo` срабатывает через 5 минут после нарушения.
4. После запуска Analytics догоняет: отставание падает, p99 возвращается в SLO.

**Что заметить:** если p99 после рестарта не возвращается, а отставание не падает — потребитель обрабатывает медленнее, чем пишется поток. Это вопрос масштабирования: партиций и экземпляров (урок 3), а не наблюдаемости.

## Грабли

> [!warning] Трейс, который длится сутки
> **Симптом:** в бэкенде трейсинга трейсы заказов обрезаны или вообще не открываются. **Почему плохо:** родительская связь протянута через сагу или replay, и один трейс растянулся на часы и тысячи span'ов; бэкенды режут такие трейсы, а UI их не показывает. **Что вместо:** на асинхронных границах с большим разрывом во времени — ссылки (links), каждый шаг саги — отдельный трейс.

> [!warning] Lag в сообщениях без контекста
> **Симптом:** алерт «lag > 10 000» звенит каждую ночь (батчевый импорт) и молчит в Чёрную пятницу, когда 10 000 — это 7 секунд. **Почему плохо:** «Lag 50 000» — норма для батчевого ETL и катастрофа для платежей; число сообщений ничего не говорит о времени. **Что вместо:** алерт на lag во времени или возраст старейшего сообщения относительно SLO.

> [!warning] High-cardinality атрибуты в метриках
> **Симптом:** через неделю хранилище метрик тормозит и дорожает в разы. **Почему плохо:** `orderId` или `messaging.message.id` как тег метрики создаёт отдельный временной ряд на каждый заказ — миллионы рядов. **Что вместо:** в span'ы — да, в метрики — нет. В метриках только то, у чего десятки значений: топик, тип события, группа потребителей.

> [!warning] Baggage с PII
> **Симптом:** email покупателя виден в заголовках сообщений внешнего почтового провайдера и в логах брокера. **Почему плохо:** baggage уходит во все заголовки всех следующих сообщений и HTTP-вызовов, включая внешние системы. **Что вместо:** никаких email/телефонов в baggage; только технические ключи без смысла для постороннего (`tenant`, `channel`).

> [!warning] Забытый `AddSource`
> **Симптом:** RabbitMQ.Client 7 «умеет трейсинг», а span'ов RabbitMQ в трейсе нет. **Почему плохо:** библиотека создаёт span'ы, но OTel их не собирает, и трейс выглядит оборванным там, где его на самом деле можно было увидеть. **Что вместо:** список источников в `AddSource` — часть стандарта сервиса; проверка — тест или ручной трейс после каждого нового клиента брокера.

> [!warning] Ошибка без статуса
> **Симптом:** в логах исключения, а в трейсе все span'ы зелёные. **Почему плохо:** при разборе инцидента по трейсу не видно, на каком шаге упала обработка. **Что вместо:** в `catch` consumer'а — `SetStatus(Error)` и запись исключения в span.

## 💡 Архитектор-угол

Для событийной системы SLO формулируются как **«событие X обработано потребителем Y за N секунд в 99% случаев»**, а не как latency API. Это меняет и разговор с бизнесом: «письмо о подтверждении уходит за минуту», «продажи видны на дашборде через 5 секунд», «о перегреве холодильника мы узнаём за 30 секунд» — это обещания, которые бизнес понимает, а архитектура должна выполнять.

Зафиксируй в стандарте команды:

- обязательный `traceparent` в каждом сообщении (часть конверта CloudEvents, урок 8) и в каждой outbox-строке;
- обязательные метрики у каждого потребителя и издателя: e2e latency, lag во времени, DLQ, outbox backlog;
- дашборд потока на каждую интеграцию и алерты с разной срочностью;
- правило «высококардинальное — только в span'ы».

Такой стандарт — тоже fitness function: новый сервис без этих метрик не проходит ревью. Общая база — [[Observability]] и урок 13 [[Distributed Systems Resilience — курс/00 — Оглавление|курса Resilience]] (retry amplification, masked failures): там те же идеи для синхронных вызовов.

## Самопроверка

> [!question]- Почему трейс рвётся на брокере и как это исправить?
> Брокер не знает о трейсинге; контекст живёт в памяти процесса (`Activity.Current`). Нужно инжектить `traceparent` в заголовки сообщения у producer'а и извлекать у consumer'а. Если между запросом и публикацией есть outbox — сохранять `traceparent` в колонке outbox-строки, иначе трейс оборвётся на `INSERT`.

> [!question]- Когда использовать span link вместо parent?
> Batch consume (несколько родителей), fan-in, outbox relay с пачками, долгие саги и replay — когда отношение «один родитель» неверно или трейс стал бы слишком длинным.

> [!question]- Чем end-to-end latency лучше consumer lag для SLO?
> Она в секундах и отражает пользовательский опыт; lag в сообщениях зависит от скорости потока и ничего не говорит о времени. В Shop 50 000 сообщений — это 33 секунды в пик Чёрной пятницы и 7 часов ночью.

> [!question]- Какие метрики покажут, что outbox relay завис?
> Рост outbox backlog и возраста старейшей неотправленной строки при нулевом publish rate.

> [!question]- Почему messaging semantic conventions — риск для дашбордов?
> Статус Development: имена атрибутов уже менялись между версиями; дашборды и алерты надо привязывать к своим стабильным именам или фиксировать версию конвенций.

> [!question]- Письмо «заказ подтверждён» приходит через 40 минут, HTTP-дашборд зелёный. В каком порядке ты будешь искать причину?
> Найти трейс конкретного заказа и посмотреть, между какими span'ами разрыв. Параллельно — метрики участков по порядку пути: outbox backlog (relay), e2e latency и lag Notifications в `orders.v1`, длина очереди `email.send` и retry rate почтового воркера, DLQ. Участок, где метрика растёт, — узкое место.

> [!question]- Почему `orderId` можно класть в атрибуты span'а, но нельзя — в атрибуты метрики?
> Span — одна запись про одно событие, атрибут просто хранится рядом. Метрика агрегируется по комбинациям атрибутов: каждый новый `orderId` создаёт новый временной ряд, и хранилище получает миллионы рядов.

> [!question]- Почему трейс телеметрии склада начинается на Telemetry.Ingest, а не на устройстве, и как тогда мерить задержку?
> Передавать `traceparent` с ESP32 дорого (память, трафик, батарея) при замере каждые 5 секунд. Трейс начинается на Ingest с атрибутами `deviceId` и `seq`, а e2e latency считается от поля `ts`, которое ставит устройство.

## Задание

> [!info] Перед началом
> Задания продолжают EventLab: Orders.Api с outbox и relay в Kafka `orders.v1`, Analytics.Worker, Telemetry.Ingest, RabbitMQ с MQTT. Aspire Dashboard (или Jaeger + Grafana) поднимается в `compose.yaml` или AppHost. Заметки о результатах — в `lab/13-observability.md`.

- [ ] **1.** Подключить OTel ко всем сервисам EventLab, экспорт в Aspire Dashboard.

> [!info] Как делать задание 1
> **Зачем.** Без единой телеметрии каждый следующий шаг (трейсы, метрики, алерты) придётся делать по-разному в каждом сервисе. Один общий модуль — один стандарт.
>
> **Как это выглядит на реальных проектах.** Общий метод расширения в проекте вроде `ServiceDefaults` (в Aspire он создаётся шаблоном): каждый сервис вызывает `builder.AddServiceDefaults()` и получает OTel с одинаковыми источниками, метриками и экспортом.
>
> **Как делать.**
> 1. Создай (или дополни) `EventLab.ServiceDefaults` с регистрацией из шага 1 Практики.
> 2. Подключи его во все сервисы: Orders.Api, Orders.Relay, Analytics.Worker, Telemetry.Ingest.
> 3. Запусти лабу, сделай один заказ и найди в Aspire Dashboard его HTTP-span.
> 4. Запиши в `lab/13-observability.md`, какие источники span'ов видны, а каких ещё нет.
>
> **Готово, когда:** все сервисы видны в Aspire Dashboard; у каждого есть хотя бы один span и runtime-метрики; список источников в `AddSource` один и тот же во всех сервисах.
>
> **Время:** 30–45 мин.

- [ ] **2.** Реализовать propagation для Kafka (обёртка) и проверить встроенную для RabbitMQ.Client 7.

> [!info] Как делать задание 2
> **Зачем.** Это главная починка урока: без передачи контекста трейс обрывается на каждом брокере, и сквозной картины нет.
>
> **Как это выглядит на реальных проектах.** Обёртка над клиентом Kafka живёт в общем пакете (`EventLab.Messaging`) — бизнес-код не вызывает `ProduceAsync` напрямую (это же правило станет fitness function в уроке 14). Для RabbitMQ проверяют, что библиотечная инструментация включена и действительно передаёт контекст.
>
> **Как делать.**
> 1. Перенеси `KafkaTracing` из шага 2 Практики в `EventLab.Messaging`; используй его в relay и в цикле Analytics (шаг 4).
> 2. Опубликуй сообщение и посмотри в заголовки в Kafka UI (или `kcat -C -f '%h\n'`): там должен быть `traceparent`.
> 3. Для RabbitMQ: отправь команду в `payments.requests`, проверь, что в трейсе появились span'ы `RabbitMQ.Client.Publisher` и `.Subscriber` и что они в одном трейсе.
> 4. Сломай намеренно: убери `RabbitMQ.Client.*` из `AddSource` и убедись, что span'ы пропали. Верни.
>
> **Готово, когда:** в заголовках Kafka-сообщений есть `traceparent`; consumer-span Analytics — потомок producer-span'а; RabbitMQ-участок виден в трейсе; в заметке записано, что инструментировано библиотекой, а что вашей обёрткой.
>
> **Время:** 1–1,5 ч.

- [ ] **3.** Сохранить `traceparent` в outbox и получить сквозной трейс `POST /orders` → Analytics.

> [!info] Как делать задание 3
> **Зачем.** Outbox — самая незаметная граница: между запросом и публикацией лежит таблица. Именно здесь трейс обычно рвётся, даже когда брокеры инструментированы.
>
> **Как это выглядит на реальных проектах.** Две колонки `trace_parent` и `trace_state` в outbox-таблице, заполняются в том же месте, где создаётся outbox-строка (часто — в interceptor'е EF Core, урок 8 курса DDD). Relay восстанавливает контекст при публикации.
>
> **Как делать.**
> 1. Миграцией добавь колонки `trace_parent text null`, `trace_state text null`.
> 2. Заполняй их при создании outbox-строки (шаг 3 Практики).
> 3. В relay восстанавливай контекст и передавай его в `StartProduce`.
> 4. Сделай заказ и найди в Aspire один трейс со всеми ступеньками: `POST /orders` → `INSERT` → `orders.v1 publish` → `orders.v1 process` → upsert.
> 5. Запиши в заметку длительность каждого разрыва: «запрос → публикация» (опрос relay) и «публикация → обработка» (отставание потребителя).
>
> **Готово, когда:** один заказ — один трейс от HTTP до Analytics; строки outbox без `trace_parent` (старые) не роняют relay; в заметке есть скриншот или описание трейса с цифрами.
>
> **Время:** 45–60 мин.

- [ ] **4.** Добавить метрики e2e latency, outbox backlog, DLQ size; сделать дашборд (Grafana или Aspire).

> [!info] Как делать задание 4
> **Зачем.** Трейс отвечает про одно событие; метрики — про поток. Дашборд потока — то, что дежурный открывает первым при жалобе «письма идут долго».
>
> **Как это выглядит на реальных проектах.** На каждую интеграцию — дашборд из четырёх рядов: вход (publish rate, outbox backlog и возраст), брокер (lag во времени, DLQ), потребитель (RED, retry rate), результат (e2e latency p50/p99 против линии SLO). Рядом — правила алертов в репозитории.
>
> **Как делать.**
> 1. Добавь гистограмму `eventlab.event.e2e_latency` в Analytics и Telemetry.Ingest (у телеметрии — от поля `ts` устройства).
> 2. Добавь `OutboxStats` из шага 5 в Orders.Relay и Telemetry.Ingest.
> 3. Метрику размера DLQ возьми из брокера (Kafka exporter, RabbitMQ management/Prometheus-плагин) или посчитай своим gauge.
> 4. Собери дашборд из четырёх рядов (см. выше) и опиши правила алертов как в шаге 6.
> 5. Запиши SLO для трёх потоков Shop (раздел 8 Теории) в заметку.
>
> **Шаблон** для заметки:
>
> ```markdown
> ## SLO потоков EventLab
> | Поток | SLO | Метрика | Алерт |
> |---|---|---|---|
> | orders.v1 → Analytics | 99% за 5 с | eventlab.event.e2e_latency p99 | > 5 с 5 мин → page |
> | OrderConfirmed → письмо | 99% за 60 с | ... | ... |
> | Замер склада → readings | 99% за 10 с | ... | ... |
> ```
>
> **Готово, когда:** на дашборде есть e2e latency p99 с линией SLO, outbox backlog и возраст, lag во времени, DLQ; у метрик нет высококардинальных атрибутов; правила алертов записаны в репозитории.
>
> **Время:** 1,5–2 ч.

- [ ] **5.** Остановить Analytics на 5 минут — увидеть рост lag/e2e и восстановление.

> [!info] Как делать задание 5
> **Зачем.** Метрики и алерты, которые ни разу не видели аварию, — непроверенная гипотеза. Этот эксперимент — маленькая репетиция chaos-сценария C3 итогового проекта.
>
> **Как это выглядит на реальных проектах.** Game day: команда заранее записывает ожидания («алерт сработает через ~5 минут, после рестарта догоним за ~2 минуты»), ломает систему в контролируемых условиях и сравнивает факт с ожиданием.
>
> **Как делать.**
> 1. Запусти генератор заказов на постоянной частоте (например, 50 заказов в секунду).
> 2. Запиши ожидания в заметку.
> 3. Останови Analytics на 5 минут, затем запусти.
> 4. Сними с дашборда: максимум lag во времени, момент срабатывания алерта, время догоняния.
> 5. Сравни с ожиданиями; если алерт не сработал или сработал поздно — поправь правило.
>
> **Готово, когда:** в заметке есть ожидания, факт и вывод; алерт сработал; после рестарта p99 вернулся в SLO; если не вернулся — записана причина (не хватает партиций или экземпляров).
>
> **Время:** 30–45 мин.
