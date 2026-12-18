[[04 — Команды роботу безопасно|← Урок 4]] · [[00 — Оглавление|Оглавление]] · Следующий: [[06 — Мультимодальный LLM — описание сцены]]

# Урок 5 — ESP32-S3-CAM → .NET → ONNX Runtime YOLO

> [!abstract] Rebase на ArduinoEducation (2026-12-18)
> **Что уже есть в репо:** HW-679 ESP32-S3-CAM (N16R8, сенсор **GC2145** — без аппаратного JPEG) с прошивкой `firmware/src/camera/lesson26_fpv_robot.cpp`: RGB565 + программный `frame2jpg()` (`JPEG_QUALITY = 80`), QVGA, MJPEG на `:81/stream`, FPV-страница `/`, `/drive`, `/stats` на `:80`; телеметрия `sensors/esp32cam/{fps,rssi}`; IP **192.168.0.X** (DHCP, резервирование ещё не сделано — CLAUDE.md репо). Дашборд показывает поток в `<img>` (`dashboard/src/CameraPanel.tsx`). Одиночный снимок `/jpg` был в upstream-уроке 23 (`esp32-lessons/src/lessons-advance/lesson23_cam_snapshot.cpp`), **в текущей прошивке камеры его нет**. Замер на этой плате (`lesson24_cam_stream.md`): QVGA **10.2** к/с, VGA **2.9**, SVGA **1.6** — упор в CPU, не в Wi-Fi.
> **Чего нет:** серверного зрения вообще — ни ONNX, ни сервиса кадров, ни таблицы детекций (Этап 8 продвинутого гайда не начат).
> **Что строим в этом уроке:** **новое** — сервис Vision на .NET 10 + ONNX Runtime YOLO, который **сам забирает кадры с камеры (pull)**, а не ждёт POST; доработка прошивки камеры — перенос `/jpg` из урока 23 (рекомендуется) или чтение кадров из MJPEG без правки прошивки (fallback); детекции → БД + событие `events.esp32.detection` + SignalR в существующий React-дашборд (оверлей боксов поверх `CameraPanel`).
> **⏱️ Ориентир (rebase):** 7 ч (было 6 ч) — +1 ч на `/jpg` в прошивке камеры, делёжку камеры между стримом и снимком и учёт GC2145 (программный JPEG, низкие к/с).

> [!summary] Коротко
> ESP32-S3-CAM не распознаёт объекты — он делает то, что умеет хорошо: отдаёт **JPEG** (на OV2640 — сжатый сенсором; на моём **GC2145** — сжатый CPU S3 через `frame2jpg()`, поэтому дороже и медленнее). Камера раз в N секунд (или по команде `snapshot`) делает `HTTP POST` кадра в `Fleet.Vision`. Сервис декодирует, делает **letterbox** до 640×640, гонит через **YOLO11n в ONNX Runtime**, применяет **NMS** и пишет детекции в БД + событие `fleet.events.{robot}.detection`. Главные архитектурные решения урока: *где* делать инференс (edge vs сервер), *как* доставлять кадры (HTTP, не MQTT) и *какая лицензия* у модели.

## Цель

Получить конвейер «кадр с робота → объекты с координатами в БД и в UI» с задержкой < 1 с на ноутбуке, и обосновать в ADR-004, почему инференс на сервере.

## Термины

- **ONNX** — открытый формат нейросетей; **ONNX Runtime (ORT)** — движок инференса с execution providers (CPU, CUDA, DirectML, CoreML, OpenVINO, QNN…).
- **YOLO** — семейство одностадийных детекторов; выход — боксы + классы + уверенность.
- **Letterbox** — масштабирование с сохранением пропорций и добивкой полями до квадрата.
- **NMS (Non-Maximum Suppression)** — подавление пересекающихся боксов одного объекта по IoU.
- **IoU** — площадь пересечения / площадь объединения двух боксов.
- **NCHW** — раскладка тензора: batch, channels, height, width.
- **Execution Provider (EP)** — бэкенд ORT под конкретное железо.

## Теория

### Где делать инференс

| Вариант | Задержка | Точность | Цена/сложность | Вердикт для проекта |
|---|---|---|---|---|
| На ESP32-S3 (ESP-DL / TFLite Micro) | 100–1000 мс, 96×96 | низкая, 1–2 класса | бесплатно, но сложно | только «есть человек / нет» — урок 10 |
| На Pi 2 (ARMv7) | секунды на кадр ⚠️ | YOLO-nano | бесплатно | не стоит — урок 11 |
| **На сервере (.NET + ORT CPU)** | 30–150 мс на ноутбуке ⚠️ | YOLO11n/s, 80 классов COCO | бесплатно | ✅ основной путь |
| Pi 5 + Hailo / Jetson | 10–30 мс на борту | высокая | $200–400 | v1, когда нужна автономность без сети |
| Облачный vision API / Claude | 1–5 с | семантика, текст | платно за кадр | для описания, не для детекции — урок 6 |

ADR-004: детекция на сервере — потому что сеть уже есть (робот без сети всё равно стоит), а CPU ноутбука на порядки сильнее ESP32. Цена решения — зависимость от Wi-Fi и пропускной способности (≈ 30 КБ/кадр).

> [!important] GC2145 меняет экономику кадра
> На OV2640 кадр «бесплатен» для CPU — его сжимает сенсор. На GC2145 каждый JPEG — это работа CPU S3: QVGA ≈ 0.1 с, VGA ≈ 0.35 с, SVGA ≈ 0.6 с на кадр (обратные величины замеренных 10.2 / 2.9 / 1.6 к/с). Следствия для архитектуры:
> - **Частота детекции — 0.5–2 Гц**, а не «каждый кадр потока»: каждый снимок отнимает к/с у FPV-стрима человека.
> - **Разрешение — компромисс.** QVGA (320×240) при letterbox до 640 растягивается ×2: мелкие/далёкие объекты YOLO теряет. VGA-снимок (640×480) ложится в 640 без апскейла, но стоит ≈ 0.35 с CPU камеры. Для детекции бери VGA-снимки по запросу, для FPV — QVGA-стрим.
> - **Переключение `set_framesize` во время стрима** сбивает стрим (буферы пересоздаются). Поэтому либо снимок в разрешении стрима (QVGA), либо на время снимка VGA стрим ставится на паузу — решение в ADR.
> - **Pull, а не push.** Камеру и так нагружает сжатие — лишний HTTP-клиент на ней (POST, ретраи, таймауты) не нужен. Сервер сам решает, когда ему кадр, и сам делает backpressure.
> - Если когда-нибудь поставишь OV2640 (тот же разъём, `PIXFORMAT_JPEG`, `fb->buf` напрямую) — путь push по POST из кода ниже становится дешёвым, а к/с вырастут в разы. Код урока поддерживает оба пути.

### Почему кадры по HTTP, а не через MQTT/RabbitMQ

- JPEG 20–60 КБ — плохой «пассажир» для брокера, рассчитанного на маленькие сообщения (буферы PubSubClient, память брокера, quorum-репликация).
- Паттерн **Claim Check**: бинарь кладётся в хранилище (диск/Blob/S3), а в брокер идёт ссылка + метаданные. Мы делаем так же: Vision сохраняет кадр и публикует событие с `frameId`.

```mermaid
sequenceDiagram
    participant CAM as ESP32-S3-CAM
    participant V as Fleet.Vision
    participant ORT as ONNX Runtime
    participant FS as Frame store
    participant MQ as RabbitMQ
    CAM->>V: POST /frames/r1 (image/jpeg, X-Frame-Seq, X-Device-Token)
    V->>FS: save frames/r1/2027-…/123.jpg
    V->>ORT: tensor 1×3×640×640
    ORT-->>V: 1×84×8400
    V->>V: decode + NMS
    V->>MQ: fleet.events.r1.detection {frameId, objects[]}
    V-->>CAM: 202 Accepted
```

### Формат выхода YOLO11 (COCO, 640)

Выход `output0` формы **[1, 84, 8400]**: 8400 «якорей» (сетки 80², 40², 20²), для каждого 4 числа бокса (cx, cy, w, h в пикселях входа 640) + 80 оценок классов. Это формат YOLOv8/11; **YOLO26** экспортируется NMS-free с другим выходом ⚠️ — проверь форму выхода в Netron перед кодом.

> [!warning] Лицензия
> Ultralytics YOLO (v8/11/26) — **AGPL-3.0** или коммерческая Enterprise-лицензия. Для личного портфолио — ок. Для клиента/продукта — либо лицензия, либо Apache-2.0 альтернативы (RT-DETR в реализациях с Apache-лицензией, YOLOX, D-FINE) ⚠️ — проверь лицензию конкретных весов. Это архитектурное решение, его пишут в ADR.

## Практика

### Практика в репо ArduinoEducation (основной путь — pull)

> [!example] Шаги
> 1. **Кадр с камеры — вариант А (рекомендуется): перенести `/jpg` из урока 23 в `lesson26_fpv_robot.cpp`.** Зарегистрировать `httpd_uri_t uriJpg = { "/jpg", HTTP_GET, jpgHandler, NULL }` на сервере `:80` рядом с `/`, `/drive`, `/stats`. В обработчике: `esp_camera_fb_get()` → `frame2jpg(fb, JPEG_QUALITY, &jpg, &len)` → **`esp_camera_fb_return(fb)` сразу после сжатия** → отдать `jpg` с `Cache-Control: no-store` → `free(jpg)`. Камеру делят две задачи (`:81/stream` и `:80/jpg`) — `fb_count = 2` и `CAMERA_GRAB_LATEST` это позволяют, но к/с стрима на время снимка просядут. Опционально `?size=vga` — с паузой стрима (см. callout выше). Публиковать в MQTT из HTTP-обработчика нельзя (PubSubClient не потокобезопасен — в прошивке для этого уже есть FreeRTOS-очередь).
> 2. **Вариант Б (fallback, без правки прошивки): читать MJPEG.** Vision открывает `http://192.168.0.X:81/stream`, парсит `multipart/x-mixed-replace` по boundary и берёт **последний** полный JPEG раз в 0.5–1 с, остальное выбрасывает. Минусы: держит одного «клиента» стрима (к/с у дашборда делятся), только QVGA. Плюс: ноль изменений на камере.
> 3. **Vision-сервис.** Новый проект `Vision` (.NET 10 после апгрейда в уроке 1). Архитектурное решение «отдельный процесс или `BackgroundService` в API» → ADR; если отдельный проект в корне репо — `<Compile Remove="Vision/**" />` в `TelemetryApi.csproj` (Web SDK глобит все `*.cs`), либо переход на `src/` + `TelemetryApi.slnx`. В `deploy/compose.yaml` — новый сервис, **без** публикации порта наружу (как Postgres/AMQP).
> 4. **Pull-воркер.** `PeriodicTimer` 1 Гц → `HttpClient` (через `IHttpClientFactory`, таймаут 2 с — см. курс Resilient HTTP) → `GET /jpg?t=<ticks>` (кеш-бастинг, как в уроке 23) → тот же `Channel` с `DropOldest` и `DetectionWorker` из кода ниже. URL камеры — из конфигурации (`Camera__Url`, как `CAM_URL` в `~/robot/.env`), не хардкод.
> 5. **Хранилище и контракт.** Кадр → диск/volume (`frames/esp32cam/…`, Claim Check), таблица `detections` в той же PostgreSQL, событие `events.esp32.detection` в `amq.topic` (namespace `events.*`, не `sensors.#` — иначе `TelemetryConsumer` попробует распарсить JSON как число). Счётчик людей можно дополнительно публиковать голым числом `sensors/esp32cam/persons` — тогда он сам появится в БД и на графике без правки ingestion.
> 6. **UI.** В существующем React-дашборде: SignalR-сообщение `detection` (новый метод хаба рядом с `reading` в `TelemetryHub`) → оверлей боксов поверх `<img>` в `CameraPanel.tsx`. Координаты — в пикселях исходного кадра; если стрим QVGA, а детекция по VGA — масштабируй.
> 7. **Сеть.** Сделать DHCP-резервирование для камеры (`192.168.0.X`) — открытый пункт CLAUDE.md репо; иначе pull-воркер однажды «ослепнет».

> [!note] Код ниже (`Fleet.Vision`, push `POST /frames/r1`, `fleet.events.*`) — целевой дизайн / референс
> Детектор, letterbox, NMS, канал с `DropOldest` переносятся в репо как есть. Транспорт кадров в репо — pull `/jpg` (вариант А) или MJPEG (вариант Б); push POST — путь для OV2640 или для камеры без входящих соединений (NAT, 4G).

### Прошивка камеры: снимок и POST (референс — push-вариант)

```cpp
// firmware/cam-esp32s3 — секция [env:cam] как [cam_s3] из Этапа 6:
// board = esp32-s3-devkitc-1, board_build.arduino.memory_type = qio_opi, -DBOARD_HAS_PSRAM
#include <HTTPClient.h>
#include "esp_camera.h"

uint32_t frameSeq = 0, lastShot = 0;

void postFrame() {
  camera_fb_t* fb = esp_camera_fb_get();
  if (!fb) return;
  HTTPClient http;
  http.setTimeout(3000);
  http.begin(String("http://") + VISION_HOST + ":5080/frames/" ROBOT_ID);
  http.addHeader("Content-Type", "image/jpeg");
  http.addHeader("X-Frame-Seq", String(++frameSeq));
  http.addHeader("X-Device-Token", DEVICE_TOKEN);  // урок 12: заменить на HTTPS + per-device секрет
  int code = http.POST(fb->buf, fb->len);
  esp_camera_fb_return(fb);                         // ОБЯЗАТЕЛЬНО, иначе через fb_count кадров NULL
  http.end();
  if (code != 202) Serial.printf("vision: %d\n", code);
}

void loop() {
  if (millis() - lastShot > 2000) { lastShot = millis(); postFrame(); }  // 0.5 к/с достаточно для детекции
}
```

Конфиг камеры: `FRAMESIZE_VGA`, `jpeg_quality = 12`, `fb_count = 2`, `CAMERA_GRAB_LATEST` — берём свежий кадр, а не залежавшийся в буфере. MJPEG-поток для человека (`:81/stream` из урока 24 Этапа 6) остаётся параллельно.

> [!warning] Этот код — для OV2640
> `http.POST(fb->buf, fb->len)` отправляет буфер как JPEG — так можно только с сенсором, который отдаёт `PIXFORMAT_JPEG`. На **GC2145** `fb->buf` — сырой RGB565 (VGA = 600 КБ), поэтому сначала `frame2jpg(fb, 80, &jpg, &len)`, затем `esp_camera_fb_return(fb)`, POST `jpg`, `free(jpg)`. И `jpeg_quality = 12` для GC2145 не используется (в прошивке так и подписано — «unused with RGB565»); качество задаёт `JPEG_QUALITY` у `frame2jpg` (0…100, больше = лучше).

> [!note] Переход со старых топиков
> В Этапе 6 камера публиковала пульт в `commands/esp32/drive`. В платформе команды идут только через `Fleet.Api` (урок 4) — FPV-пульт камеры переводим на `POST /robots/r1/commands`, иначе существует обходной путь мимо политик и аудита.
> В репо это пока **не сделано** и сознательно оставлено: FPV-страница камеры по-прежнему публикует D-pad в `commands/esp32/drive` (`lesson26_fpv_robot.cpp`), и CLAUDE.md репо запрещает ломать этот путь без решения. Переход — по ADR «голый `drive`» из урока 4 (`POST /api/robot/esp32/commands` или хотя бы ACL брокера).

> [!tip] Fallback без камеры на роботе
> Весь урок проходится на ноутбуке: `Fleet.RobotSim --frames ./samples/*.jpg` постит кадры из папки (или с веб-камеры ноутбука через OpenCvSharp) в тот же `POST /frames/sim1`. Никакого нового железа — ESP32-S3-CAM из Этапа 6 просто делает то же самое «по-настоящему».
> В репо: добавь в `simulator/` режим `--camera ./samples` — маленький Kestrel-эндпоинт `GET /jpg`, отдающий файлы по кругу. Vision-воркер не отличит его от камеры: меняется только `Camera__Url`.

### Fleet.Vision: детектор на ONNX Runtime

```bash
pip install ultralytics
yolo export model=yolo11n.pt format=onnx imgsz=640 opset=17   # → yolo11n.onnx
dotnet add package Microsoft.ML.OnnxRuntime     # 1.27.x на 2026-12 ⚠️
dotnet add package SkiaSharp
```

```csharp
public sealed record Detection(string Label, float Confidence, float X, float Y, float W, float H);

public sealed class YoloDetector : IDisposable
{
    private readonly InferenceSession _session;
    private readonly string[] _labels;
    private const int Size = 640;

    public YoloDetector(string modelPath, string[] labels)
    {
        var opts = new SessionOptions { GraphOptimizationLevel = GraphOptimizationLevel.ORT_ENABLE_ALL };
        opts.IntraOpNumThreads = Environment.ProcessorCount / 2;
        // opts.AppendExecutionProvider_CUDA(); // или DML на Windows — если есть GPU
        _session = new InferenceSession(modelPath, opts);  // ДОРОГО: один раз, singleton
        _labels = labels;
    }

    public IReadOnlyList<Detection> Detect(ReadOnlySpan<byte> jpeg, float confThreshold = 0.35f, float iouThreshold = 0.45f)
    {
        using var bmp = SKBitmap.Decode(jpeg);
        var (input, scale, padX, padY) = Letterbox(bmp);

        using var results = _session.Run([NamedOnnxValue.CreateFromTensor("images", input)]);
        var output = results[0].AsTensor<float>();          // [1, 84, 8400]
        int anchors = output.Dimensions[2], classes = output.Dimensions[1] - 4;

        var candidates = new List<Detection>();
        for (int a = 0; a < anchors; a++)
        {
            int best = 0; float bestScore = 0;
            for (int c = 0; c < classes; c++)
            {
                var s = output[0, 4 + c, a];
                if (s > bestScore) { bestScore = s; best = c; }
            }
            if (bestScore < confThreshold) continue;
            float cx = output[0, 0, a], cy = output[0, 1, a], w = output[0, 2, a], h = output[0, 3, a];
            // обратно в координаты исходного кадра
            candidates.Add(new(_labels[best], bestScore,
                (cx - w / 2 - padX) / scale, (cy - h / 2 - padY) / scale, w / scale, h / scale));
        }
        return Nms(candidates, iouThreshold);
    }

    private static (DenseTensor<float>, float, float, float) Letterbox(SKBitmap src)
    {
        float scale = Math.Min((float)Size / src.Width, (float)Size / src.Height);
        int nw = (int)(src.Width * scale), nh = (int)(src.Height * scale);
        float padX = (Size - nw) / 2f, padY = (Size - nh) / 2f;
        using var canvasBmp = new SKBitmap(Size, Size);
        using (var canvas = new SKCanvas(canvasBmp))
        {
            canvas.Clear(new SKColor(114, 114, 114));
            canvas.DrawBitmap(src, SKRect.Create(padX, padY, nw, nh));
        }
        var t = new DenseTensor<float>([1, 3, Size, Size]);
        for (int y = 0; y < Size; y++)
        for (int x = 0; x < Size; x++)
        {
            var p = canvasBmp.GetPixel(x, y);               // для прода — Span по Pixels, не GetPixel
            t[0, 0, y, x] = p.Red / 255f; t[0, 1, y, x] = p.Green / 255f; t[0, 2, y, x] = p.Blue / 255f;
        }
        return (t, scale, padX, padY);
    }

    private static List<Detection> Nms(List<Detection> dets, float iouThr)
    {
        var result = new List<Detection>();
        foreach (var group in dets.GroupBy(d => d.Label))           // class-aware NMS
        {
            var sorted = group.OrderByDescending(d => d.Confidence).ToList();
            while (sorted.Count > 0)
            {
                var top = sorted[0]; result.Add(top); sorted.RemoveAt(0);
                sorted.RemoveAll(d => IoU(top, d) > iouThr);
            }
        }
        return result;
    }

    private static float IoU(Detection a, Detection b)
    {
        float x1 = Math.Max(a.X, b.X), y1 = Math.Max(a.Y, b.Y);
        float x2 = Math.Min(a.X + a.W, b.X + b.W), y2 = Math.Min(a.Y + a.H, b.Y + b.H);
        float inter = Math.Max(0, x2 - x1) * Math.Max(0, y2 - y1);
        return inter / (a.W * a.H + b.W * b.H - inter + 1e-6f);
    }

    public void Dispose() => _session.Dispose();
}
```

### Endpoint с backpressure

```csharp
builder.Services.AddSingleton(sp => new YoloDetector("models/yolo11n.onnx", CocoLabels.All));
builder.Services.AddSingleton(Channel.CreateBounded<FrameJob>(new BoundedChannelOptions(8)
    { FullMode = BoundedChannelFullMode.DropOldest }));          // старые кадры не нужны
builder.Services.AddHostedService<DetectionWorker>();            // 1–2 воркера = число параллельных Run

app.MapPost("/frames/{robotId}", async (string robotId, HttpRequest req, Channel<FrameJob> ch, IFrameStore store) =>
{
    if (!DeviceAuth.IsValid(robotId, req.Headers["X-Device-Token"])) return Results.Unauthorized();
    using var ms = new MemoryStream();
    await req.Body.CopyToAsync(ms);
    if (ms.Length is 0 or > 300_000) return Results.BadRequest();
    var frameId = await store.SaveAsync(robotId, ms.ToArray());
    await ch.Writer.WriteAsync(new FrameJob(robotId, frameId));
    return Results.Accepted();
}).DisableAntiforgery();
```

## Грабли

> [!warning] Модель грузится на каждый запрос
> `new InferenceSession` — сотни миллисекунд и десятки МБ. Только singleton. `Run` потокобезопасен, но параллельные вызовы делят CPU — ограничь число воркеров.

> [!warning] Растянуть вместо letterbox
> Ресайз 640×480 → 640×640 без сохранения пропорций искажает объекты, точность заметно падает, а координаты боксов «едут».

> [!warning] Порядок каналов и нормализация
> YOLO из Ultralytics ждёт RGB, 0..1, NCHW. BGR или 0..255 — модель «видит» мусор, и уверенность всех классов ~0.

> [!warning] Снимок съедает к/с FPV
> На GC2145 каждый `/jpg` — это `frame2jpg` на том же CPU, что сжимает стрим. Pull 1 Гц на QVGA отнимает ≈ 1 кадр/с у человека, VGA-снимок — ≈ 3–4 кадра стрима. Ставь лимит частоты в Vision и смотри `fps` камеры в телеметрии (`sensors/esp32cam/fps`) — это готовая метрика регрессии.

> [!warning] `esp_camera_fb_return` и HTTP-ошибки
> Если вернуть кадр только в ветке успеха, при недоступном сервере буферы закончатся. Возврат — сразу после отправки, при любом исходе.

> [!warning] Детекция ≠ понимание
> YOLO скажет «person 0.82, bottle 0.6». Он не скажет «человек лежит на полу» или «на табличке написано ‘не входить’». Для этого — урок 6.

## 💡 Архитектор-угол

Типичный вопрос клиента: «давайте поставим AI на устройство». Архитектор отвечает таблицей из теории: задержка, автономность без сети, цена железа, энергопотребление, обновляемость модели, лицензия. Для этого проекта честный ответ — **гибрид**: дешёвый грубый фильтр на edge (урок 10) + точный детектор на сервере + LLM для редкой семантики. Та же модель решений применяется к видеоаналитике в ритейле, складах и умных зданиях.

## Самопроверка

> [!question]- Почему кадры не отправляются через RabbitMQ?
> Брокер оптимизирован под маленькие сообщения; бинарь в десятки КБ раздувает память и репликацию очередей. Паттерн Claim Check: кадр в хранилище, в брокер — ссылка.

> [!question]- Что означают размеры выхода [1, 84, 8400]?
> Батч 1; 84 = 4 координаты бокса + 80 классов COCO; 8400 — число предсказаний со всех трёх сеток (80² + 40² + 20²).

> [!question]- Зачем NMS?
> Соседние якоря предсказывают один объект несколько раз; NMS оставляет самый уверенный бокс и подавляет пересекающиеся с IoU выше порога.

> [!question]- Почему канал с `DropOldest`?
> При перегрузке важнее свежий кадр, чем очередь из устаревших; иначе задержка будет расти без ограничения.

> [!question]- Какой риск несёт выбор Ultralytics YOLO для коммерческого клиента?
> AGPL-3.0: при использовании в сетевом сервисе возникают обязательства раскрытия кода; нужна Enterprise-лицензия или модель с пермиссивной лицензией.

## Задание

- [ ] MJPEG-поток камеры и показ в дашборде — уже есть: `firmware/src/camera/lesson26_fpv_robot.cpp` (`:81/stream`), `dashboard/src/CameraPanel.tsx`.
- [ ] Прошивка камеры: `/jpg` перенесён из `lesson23_cam_snapshot.cpp` в `lesson26_fpv_robot.cpp` (с `fb_return` сразу после `frame2jpg`), FPV и стрим работают; **или** обоснованный выбор варианта Б (MJPEG) в ADR.
- [ ] Замер: к/с стрима (`sensors/esp32cam/fps`) без pull, с pull 1 Гц QVGA, с VGA-снимком — в ADR-004.
- [ ] Vision-сервис (.NET 10): pull-воркер, детектор, канал `DropOldest`, таблица `detections(frame_id, device_id, label, conf, bbox, time)`; проект подключён без конфликта глоба (`<Compile Remove>` или `.slnx`).
- [ ] Замерить p50/p95 времени `Run` на своём ноутбуке и на сервере `koleso` (CPU; при наличии GPU — DirectML) и записать в ADR-004.
- [ ] Событие `events.esp32.detection` при появлении `person` (не на каждом кадре — только смена состояния) + оверлей боксов в `CameraPanel.tsx` через SignalR.
- [ ] Режим `--camera` в `simulator/` — урок проходится без железа.
- [ ] DHCP-резервирование камеры; URL камеры — из конфигурации.
- [ ] (если выбран push-вариант) неверный `X-Device-Token` → 401.
