[[09 — Nuxt Robotics Control Center и SignalR|← Урок 9]] · [[00 — Оглавление|Оглавление]] · Следующий: [[11 — Апгрейд железа — Pi 5 + Hailo, Jetson, ROS 2]]

# Урок 10 — TinyML на ESP32-S3 (TensorFlow Lite Micro / Edge Impulse) — опционально по железу

> [!abstract] Rebase на ArduinoEducation (2026-12-18)
> **Что уже есть в репо:** ESP32-S3-CAM HW-679 (N16R8, `qio_opi`, сенсор **GC2145** — без аппаратного JPEG, кадр приходит как **RGB565** и сжимается `frame2jpg()`; FPV на QVGA ≈10 к/с) с прошивкой `firmware/src/camera/lesson26_fpv_robot.cpp` (env `camera`, уже публикует `sensors/esp32cam/fps|rssi`); робот на ESP32-WROOM-32 с MPU6050 (SDA 32 / SCL 17, `MPU6050_tockn`), tilt-guard и failsafe 700 мс в `firmware/src/robot/lesson30_autopilot_mdd10.cpp` (env `robot`). Контракт `sensors/<device>/<metric>` → `amq.topic` → `telemetry.ingest` → `TelemetryConsumer` принимает **любую новую метрику без изменений бэкенда**. TinyML-кода нет.
> **Что строим в этом уроке:** (A) person detection 96×96 на той же S3-CAM — вход берём прямо из RGB565-кадра (grayscale без декодирования JPEG — у GC2145 это даже удобнее, чем у OV2640); событие публикуем как `sensors/esp32cam/person` (`0`/`1`, только по изменению — как `guard`); (B) классификатор «застрял / удар / подняли» по IMU на роботе → локальный рефлекс-стоп + `sensors/esp32/stuck`. Отдельная ESP32-S3 DevKitC — по-прежнему 🕓 «решить на уроке 11».
> **⏱️ Ориентир (rebase):** 5 ч (было 4 ч) — +1 ч на интеграцию с существующими прошивками и замер «FPV + TinyML на одной плате».

> [!summary] Коротко
> TinyML — инференс крошечных моделей (десятки–сотни КБ) прямо на микроконтроллере. На флоте он нужен не вместо YOLO, а **как фильтр и рефлекс**: «есть человек в кадре / нет» без отправки кадров, «робот застрял / ударился» по IMU и току моторов за миллисекунды без сети. Делаем два варианта: **person detection 96×96** на ESP32-S3 (через `esp-tflite-micro` с ускорением ESP-NN) и **классификатор движения по IMU** из Edge Impulse на любом ESP32. Результат — не кадр, а **событие** в MQTT.

> [!tip] Железо: ничего покупать не надо
> ESP32-S3-CAM HW-679 (N16R8, GC2145) из Этапа 6 — это тот же чип ESP32-S3 с 8 МБ PSRAM, его хватает для person detection. Классификатор по IMU работает и на ESP32-WROOM-32 (робот, MPU6050 на GPIO 32/17). Отдельная ESP32-S3 DevKitC — «решить на уроке 11», если захочешь камеру и TinyML на разных платах. Свободные GPIO на HW-679 (если понадобится микрофон для keyword spotting): 1, 2, 3, 14, 21, 47, 48 (+38/39/40, если не нужна microSD); не трогать 19/20 (USB), 43/44 (UART0), 0/45/46 (strapping), 26–37 (flash + PSRAM).

## Цель

Понять ограничения TinyML (память, квантизация, точность), запустить on-device модель, встроить её результат в контракт событий платформы и сравнить с серверным YOLO по задержке, трафику и точности.

## Термины

- **TFLite Micro (LiteRT for Microcontrollers)** — интерпретатор TFLite-моделей без ОС и динамической памяти.
- **`esp-tflite-micro`** — порт Espressif (компонент ESP-IDF) с оптимизациями **ESP-NN**.
- **Tensor arena** — заранее выделенный буфер для всех тензоров модели.
- **INT8 quantization** — веса и активации в int8 вместо float32: в 4 раза меньше, быстрее, чуть менее точно.
- **Edge Impulse** — облачная платформа: сбор данных → обучение → экспорт библиотеки C++ под устройство.
- **DSP block / features** — предобработка сигнала (спектр, статистики окна) перед моделью.
- **Op resolver** — список операций, которые интерпретатор умеет выполнять для конкретной модели.

## Теория

### Где TinyML полезен в нашем флоте

| Задача | На сервере | На ESP32 (TinyML) | Выбор |
|---|---|---|---|
| Найти и классифицировать 80 типов объектов | ✅ YOLO | ❌ | сервер |
| «Есть ли человек» для решения «слать ли кадр» | возможно, но трафик | ✅ 96×96 grayscale | **edge-фильтр** |
| Удар / застревание / опрокидывание | задержка сети | ✅ IMU + ток, мс | **edge-рефлекс** |
| Ключевое слово «стоп» голосом | задержка, приватность | ✅ (S3 + микрофон) | edge, опционально |

### Конвейер TinyML

```mermaid
flowchart LR
    D[Данные<br/>кадры / IMU-окна] --> T[Обучение<br/>TF/Keras или Edge Impulse]
    T --> Q[INT8 quantization<br/>+ representative dataset]
    Q --> C[.tflite → C-массив<br/>или EI-библиотека]
    C --> F[Прошивка<br/>arena, op resolver]
    F --> E[Событие MQTT<br/>sensors/esp32cam/person]
    E --> S[Платформа: триггер<br/>кадр → YOLO → Claude]
```

### Ограничения, о которых надо помнить

| Ресурс | ESP32-WROOM-32 | ESP32-S3 N16R8 |
|---|---|---|
| SRAM | ~320 КБ доступно | ~320 КБ + **8 МБ PSRAM** |
| Векторные инструкции | нет | есть (ESP-NN использует их) |
| Person detection 96×96 int8 | на грани памяти | ✅ |
| Ориентир задержки person detection | сотни мс–секунды ⚠️ | десятки мс с ESP-NN ⚠️ (сообщество приводит ~54 мс на 240 МГц) |

Точность person detection 96×96 — грубая (это бинарный классификатор, не детектор): ложные срабатывания на постеры, промахи при плохом свете. Поэтому edge-результат — **триггер для сервера**, а не окончательное решение.

## Практика

### 0. Встраиваемся в ArduinoEducation, а не в новый репо

| Было в курсе (целевой дизайн `fleet-platform`) | В репо ArduinoEducation |
|---|---|
| `firmware/tinyml-esp32s3/` | новый env в `firmware/platformio.ini`: `camera_tinyml` (копия `[env:camera]` + `build_src_filter = +<camera_tinyml/>`); `camera` (lesson 26) не трогаем — он остаётся рабочим FPV |
| `fleet/cam1/events/person` (JSON) | `sensors/esp32cam/person`, тело — голое число `1`/`0` (контракт `TelemetryConsumer.ParseReading` = `double.Parse`), публикация **только по изменению**, как `guard`/`mode` |
| `fleet/r1/events/stuck` | `sensors/esp32/stuck` (`1`/`0`) от робота; рефлекс-стоп — в `loop()` `lesson30_autopilot_mdd10.cpp` рядом с tilt-guard и failsafe |
| `modelVersion` в JSON | отдельная метрика `sensors/<device>/model_version` (число, например `3`), публикуется при старте и после реконнекта |
| платформа «делает snapshot → YOLO» | `Fleet.Vision`/сервис урока 5 подписывается на `sensors.esp32cam.person` **отдельной очередью** (не `telemetry.ingest`) и по `1` берёт `GET http://<cam-ip>/jpg` (сейчас камера на `192.168.0.X`, DHCP-резерв ещё не сделан) |

> [!tip] Дивиденд контракта
> Ни API, ни схема БД, ни SignalR не меняются: новые метрики сразу пишутся в `sensor_readings` и летят в дашборд. В React добавь только отображение (`person`, `stuck`) — по аналогии с тем, как `useTelemetry.ts` латчит `guard`. Дашборд фильтрует по device, поэтому метрики `esp32cam` сейчас не рисуются — это осознанное место для правки.

### Вариант A: person detection на ESP32-S3-CAM (ESP-IDF компонент)

> [!note] GC2145: берём вход из RGB565, а не из JPEG
> Пример `person_detection` ждёт `PIXFORMAT_GRAYSCALE` + `FRAMESIZE_96X96` (так умеет OV2640). Поддерживает ли драйвер GC2145 в `esp32-camera` grayscale и 96×96 — ⚠️ проверь по `[CAM] сенсор PID…` и коду возврата `esp_camera_init`. Надёжный путь для нашей платы: оставить **RGB565 QVGA**, как в уроке 26, и уменьшать кадр в 96×96 grayscale программно (усреднение блоков + `Y = (R*77 + G*150 + B*29) >> 8`). JPEG при этом **не декодируется вовсе** — сырой RGB565 у нас и так в PSRAM. Плюс: FPV-поток и TinyML могут жить на одном кадре без переинициализации сенсора (см. warning ниже) — цена в к/с FPV, которую надо замерить.

```cpp
// RGB565 QVGA (320x240) -> 96x96 int8 grayscale (центральный кроп 240x240, шаг 2.5 ≈ блок 5x5 / 2)
void rgb565ToInput(const camera_fb_t* fb, int8_t* dst) {
  const uint16_t* px = (const uint16_t*)fb->buf;        // байты RGB565 у esp32-camera — big-endian ⚠️ проверь
  for (int y = 0; y < 96; y++)
    for (int x = 0; x < 96; x++) {
      int sx = 40 + x * 240 / 96, sy = y * 240 / 96;
      uint16_t p = __builtin_bswap16(px[sy * 320 + sx]);
      uint8_t r = (p >> 11) << 3, g = ((p >> 5) & 0x3F) << 2, b = (p & 0x1F) << 3;
      dst[y * 96 + x] = (int8_t)(((r * 77 + g * 150 + b * 29) >> 8) ^ 0x80);
    }
}
```

`esp-tflite-micro` — компонент ESP-IDF (`espressif/esp-tflite-micro`, 1.4.x на 2026-12). В PlatformIO удобнее всего проект с `framework = espidf` (или `arduino, espidf` — гибрид ⚠️ сверь поддержку в текущей platform-espressif32).

```ini
; firmware/tinyml-esp32s3/platformio.ini
[env:tinyml]
platform = espressif32
board = esp32-s3-devkitc-1
framework = espidf
board_build.arduino.memory_type = qio_opi   ; N16R8: octal PSRAM (см. Этап 6) ⚠️ для espidf — через sdkconfig
monitor_speed = 115200
```

```yaml
# src/idf_component.yml
dependencies:
  espressif/esp-tflite-micro: "^1.4"
  espressif/esp32-camera: "*"
```

```cpp
#include "tensorflow/lite/micro/micro_interpreter.h"
#include "tensorflow/lite/micro/micro_mutable_op_resolver.h"
#include "tensorflow/lite/schema/schema_generated.h"
#include "person_detect_model_data.h"     // из примера person_detection в esp-tflite-micro
#include "esp_heap_caps.h"

constexpr int kArenaSize = 100 * 1024;
static uint8_t* arena;
static tflite::MicroInterpreter* interpreter;

void setupModel() {
  arena = (uint8_t*)heap_caps_malloc(kArenaSize, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT); // внутренняя RAM быстрее
  const tflite::Model* model = tflite::GetModel(g_person_detect_model_data);
  static tflite::MicroMutableOpResolver<5> resolver;
  resolver.AddAveragePool2D(); resolver.AddConv2D(); resolver.AddDepthwiseConv2D();
  resolver.AddReshape(); resolver.AddSoftmax();
  static tflite::MicroInterpreter interp(model, resolver, arena, kArenaSize);
  interpreter = &interp;
  if (interpreter->AllocateTensors() != kTfLiteOk) { printf("arena too small\n"); abort(); }
}

// кадр камеры: PIXFORMAT_GRAYSCALE, FRAMESIZE_96X96 (вариант для OV2640; на GC2145 — rgb565ToInput выше)
bool personPresent(const camera_fb_t* fb, int8_t& score) {
  TfLiteTensor* input = interpreter->input(0);
  for (int i = 0; i < 96 * 96; i++) input->data.int8[i] = (int8_t)(fb->buf[i] ^ 0x80); // uint8 → int8
  if (interpreter->Invoke() != kTfLiteOk) return false;
  TfLiteTensor* out = interpreter->output(0);
  int8_t person = out->data.int8[1], noPerson = out->data.int8[0];   // порядок классов — как в примере ⚠️
  score = person;
  return person > noPerson + 20;                                      // гистерезис против дребезга
}
```

Публикуем не каждый результат, а **смену состояния** с дебаунсом (3 кадра подряд):

```cpp
// целевой дизайн курса: fleet/cam1/events/person  {"present":true,"score":87,"seq":412}
if (stableChanged) mqttPublish("fleet/" ROBOT_ID "/events/person", json, /*retain*/ false);

// в ArduinoEducation — существующий контракт, бэкенд не меняется:
//   sensors/esp32cam/person      = "1" | "0"   (по изменению)
//   sensors/esp32cam/person_score= "87"        (опционально, для калибровки порога)
// ВАЖНО: publish только из loop() — PubSubClient не потокобезопасен; если инференс идёт
// в отдельной FreeRTOS-задаче, отдавай результат через очередь, как D-pad в lesson 26.
if (stableChanged) mqtt.publish("sensors/esp32cam/person", present ? "1" : "0");
```

Платформа на событие `present=true` (`sensors.esp32cam.person` = 1) запрашивает полноразмерный кадр (`snapshot`) → YOLO → при необходимости Claude (урок 6). Трафик в покое — ноль кадров.

> [!warning] Камера одна — режим один
> На одной HW-679 нельзя одновременно держать MJPEG-поток VGA для оператора и 96×96 grayscale для модели без переинициализации сенсора. Варианты: режим «патруль» (TinyML) и режим «FPV» (поток) по команде; или вторая плата — это и есть вопрос урока 11.
>
> **На GC2145 картина другая:** поток и так идёт из RGB565 QVGA, и 96×96-вход можно взять из **того же** кадра до `frame2jpg()`. Конфликт уже не «режим сенсора», а **CPU**: `frame2jpg()` и инференс делят два ядра S3. Замерь `fps` (метрика `sensors/esp32cam/fps` уже есть) без TinyML / с инференсом на каждом 5-м кадре / на каждом кадре — и зафиксируй в ADR-010. Режим «патруль ↔ FPV» по команде делай через новый топик `commands/esp32cam/mode` (отдельный routing key, как `commands/esp32/mode` в уроке 29 — не расширяй allowlist `/drive`).

### Вариант B: «застрял / удар» по IMU на ESP32-WROOM-32 (Edge Impulse)

0. База — робот из `lesson30_autopilot_mdd10.cpp`: MPU6050 на I2C SDA **32** / SCL **17**, моторы MDD10A DIR1 **13** / PWM1 **25** / DIR2 **26** / PWM2 **33** (LEDC 8/9, 20 кГц). Сборщик — отдельный env `robot_imu_logger` (тот же `board = esp32dev`, без Wi-Fi), чтобы не трогать рабочую прошивку. Колёса на тесте класса `stuck` — упёрты в стену, **не** вывешены; на `lifted` — снять с пола руками при включённом failsafe.
1. Прошивка-сборщик шлёт окна IMU (ax, ay, az, gx, gy, gz @ 100 Гц, 1 с) + PWM моторов в Edge Impulse (data forwarder по Serial). (Телеметрия в MQTT остаётся на 5 Гц — 100 Гц нужно только локально для модели.)
2. Классы: `normal`, `stuck` (моторы крутят — ускорения нет), `bump` (пик ускорения), `lifted` (робот подняли).
3. Impulse: Spectral features + маленький NN classifier, INT8.
4. Deployment → **Arduino library** (zip) → распаковать в `lib/` проекта PlatformIO.

```cpp
#include <fleet_imu_inferencing.h>         // имя библиотеки = имя проекта в Edge Impulse

float window[EI_CLASSIFIER_DSP_INPUT_FRAME_SIZE];

void classifyWindow() {
  signal_t signal;
  numpy::signal_from_buffer(window, EI_CLASSIFIER_DSP_INPUT_FRAME_SIZE, &signal);
  ei_impulse_result_t result{};
  if (run_classifier(&signal, &result, false) != EI_IMPULSE_OK) return;
  for (size_t i = 0; i < EI_CLASSIFIER_LABEL_COUNT; i++)
    if (strcmp(result.classification[i].label, "stuck") == 0 && result.classification[i].value > 0.8f)
      onStuck();                            // локальный рефлекс: стоп + событие fleet/r1/events/stuck
}
```

Рефлекс `onStuck()` встраивается в арбитраж урока 4 как ещё одно условие остановки — **на роботе**, без сети.

В репо это значит: в `loop()` `lesson30_autopilot_mdd10.cpp` уже есть цепочка «failsafe 700 мс (ручной режим) → tilt-guard (45°/35°, 300 мс) → шаг автопилота». `stuck` встаёт рядом с tilt-guard: стоп моторов, выход из автопилота (`mode` → `0`, как при трёх «слепых» сканах), публикация `sensors/esp32/stuck` = `1` по фронту и `0` по спаду. Автопилот урока 29 особенно выигрывает: сейчас «упёрся в ножку стула, которую сонар не слышит» он распознаёт только по тайм-ауту поворота по гироскопу.

> [!warning] Не блокируй `loop()` инференсом
> `run_classifier` на WROOM без PSRAM и векторных инструкций может занять десятки мс ⚠️ — замерь `micros()`. Если дольше ~20 мс — классифицируй раз в 200–250 мс (окно 1 с скользит), иначе пострадают `mqtt.loop()`, неблокирующий сонар (`pulseIn` с тайм-аутом 15000 мкс) и failsafe — та же логика, что в README «Non-blocking autopilot».

### Сравнение (заполняешь сам)

| Метрика | TinyML person (S3) | Сервер YOLO (урок 5) |
|---|---|---|
| Задержка от события до решения | | |
| Трафик в покое, КБ/мин | | |
| Ложные срабатывания на 50 кадров | | |
| Промахи на 50 кадров | | |
| Энергопотребление (по INA219) | | |
| `fps` FPV-потока (QVGA, GC2145) с инференсом / без | | — |

## Грабли

> [!warning] Arena «на глаз»
> Мало — `AllocateTensors()` падает; много — не хватает памяти Wi-Fi/камере. Подбирай по `interpreter->arena_used_bytes()` + 10–20%.

> [!warning] Float-модель на микроконтроллере
> Float32 в 4 раза больше и в разы медленнее без FPU-ускорения векторных операций. Квантизуй в INT8 с representative dataset, проверяй точность после квантизации.

> [!warning] Обучение на «чистых» данных
> Модель, обученная на кадрах с ноутбука, проваливается на кадрах сенсора робота (у нас GC2145; шум, экспозиция, угол, цветопередача — у GC2145 часть `set_*` не поддерживается, см. урок 25). Собирай датасет тем же сенсором, в том же месте — удобно через `/jpg` урока 23 с конвертацией в 96×96 grayscale на ноутбуке **тем же** алгоритмом, что в прошивке.

> [!warning] PSRAM и скорость
> Arena в PSRAM работает, но медленнее внутренней SRAM; кадр камеры — в PSRAM, arena — по возможности во внутренней памяти. На форумах Edge Impulse есть разборы порчи кучи при неверной настройке PSRAM на S3.

> [!warning] Константный выход
> Модель всегда выдаёт один класс — чаще всего неверная нормализация входа (uint8 vs int8, zero point). Сверь `input->params.scale/zero_point`. На RGB565 — ещё и порядок байт пикселя: перепутанный endianness даёт «шумную» картинку, на которой модель уверенно видит один класс. Сохрани один 96×96-вход в Serial как PGM и посмотри глазами.

> [!warning] Новая метрика ≠ бесплатная метрика
> `TelemetryConsumer` сохранит всё, что придёт в `sensors.#`, а ретеншна в серверном Postgres нет (~20 строк/с, CLAUDE.md репо). Публикуй `person`/`stuck` **только по изменению**, а `person_score` — не чаще 1 Гц, иначе edge-фильтр, призванный экономить трафик, раздует БД.

## 💡 Архитектор-угол

TinyML — это **размещение логики по уровням** в чистом виде: что должно работать без сети (рефлексы безопасности), что экономит ресурсы (фильтр перед отправкой), что требует мощи (детекция, LLM). Архитектор оценивает не «умеет ли модель», а жизненный цикл: как обновлять модель на 100 устройствах (OTA, версия модели в телеметрии), как собирать данные для переобучения, как мониторить дрейф точности. Версию модели добавь в контракт телеметрии (`modelVersion`; в нашем контракте «одно число на топик» — метрика `model_version`).

На этом репо видно и второе архитекторское наблюдение: **хороший контракт делает edge-AI дешёвым**. Камера урока 26 подключилась к роботу без изменений бэкенда; ровно так же TinyML-события становятся «просто ещё одной метрикой». Цена той же простоты — голые числа без схемы и версии: `person` = `1` не говорит, какая модель и с каким порогом это решила. Сформулируй в ADR-010, когда этого перестанет хватать (≥ 2 моделей на флоте → JSON-конверт с `modelVersion` и `schemaVersion`, см. урок 2).

> [!question]- Зачем вообще TinyML, если камера и так шлёт поток на сервер?
> Поток идёт только оператору и только пока открыта вкладка; YOLO на сервере (урок 5) берёт одиночные снимки. TinyML даёт «смотреть всегда, но слать редко»: ноль кадров в покое и рефлекс без сети.

## Самопроверка

> [!question]- Почему TinyML person detection — триггер, а не окончательное решение?
> Это грубый бинарный классификатор 96×96 с заметной ошибкой; он дёшево решает «стоит ли смотреть», а точный ответ даёт серверный детектор.

> [!question]- Что такое tensor arena и почему её размер задаётся заранее?
> Буфер для всех тензоров; TFLite Micro не использует динамическую память, чтобы работать предсказуемо на устройствах без ОС.

> [!question]- Зачем INT8 quantization?
> Модель в 4 раза меньше и быстрее, использует целочисленные ускорения (ESP-NN); цена — небольшая потеря точности, которую надо измерить.

> [!question]- Почему рефлекс «застрял» реализуется на роботе?
> Он защищает моторы и окружение за миллисекунды и должен работать без сети — как и остальные условия безопасности (ADR-001).

> [!question]- Как обновлять модели на флоте?
> OTA-обновление прошивки/модели с версионированием, постепенный rollout, версия модели в телеметрии, откат при росте ошибок.

## Задание

- [ ] Вариант A на ESP32-S3-CAM (GC2145): env `camera_tinyml` в `firmware/platformio.ini`, вход 96×96 из RGB565, person detection + `sensors/esp32cam/person` по изменению; платформа по событию делает snapshot (`/jpg`) → YOLO (урок 5).
- [ ] Замер: `fps` FPV-потока без TinyML / с инференсом каждый 5-й кадр / каждый кадр (метрика `sensors/esp32cam/fps` уже есть в БД).
- [ ] Вариант B на ESP32-WROOM-32: env `robot_imu_logger`, датасет IMU (≥ 5 мин на класс), модель Edge Impulse, рефлекс `stuck` в `loop()` `lesson30_autopilot_mdd10.cpp` рядом с tilt-guard + метрика `sensors/esp32/stuck`.
- [ ] Дашборд (React): индикаторы `person` и `stuck` по образцу `guard`; *(опц.)* то же в Nuxt Control Center урока 9.
- [ ] Заполнить таблицу сравнения; вывод — ADR-010 «Что делаем на edge» (включая решение «FPV + TinyML на одной S3-CAM или вторая плата» → вход для урока 11).
- [ ] Добавить `model_version` в телеметрию (метрика при старте/реконнекте); в целевом JSON-контракте — поле `modelVersion`.
- [ ] Синхронизировать upstream: новые скетчи — в `esp32-lessons`, в ArduinoEducation — снапшот без секретов (`secrets.h` git-ignored, репо публичный).
