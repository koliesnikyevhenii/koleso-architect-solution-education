# GSM SIM800L — базовый гайд (на ESP32)

> Базовый курс по GSM-модулю **SIM800L**: питание, AT-команды, SMS, звонки, GPRS/HTTP, MQTT и надёжность. Иди сверху вниз — каждый урок опирается на предыдущий.
> Плата: **ESP32-WROOM-32 DevKit** (та же, что в [[ESP32 — детальный гайд основы]]). Среда: **PlatformIO**.
> В конце — [[#Приложение A. Тот же модуль на Raspberry Pi|приложение для Raspberry Pi]].

---

## 0. ESP32 или Raspberry Pi — что выбрать под SIM800L

Коротко: **ESP32**. Модулю всё равно, кто шлёт ему AT-команды по UART, но вокруг него у ESP32 почти все плюсы.

| Критерий                          | ESP32                                                                                                                              | Raspberry Pi 2                                                                                                    |
| --------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| Свободный UART                    | 3 аппаратных. `Serial` остаётся для USB-лога, `Serial2` целиком под модем                                                          | 1 UART (GPIO 14/15). Работает, но лог и отладка идут уже через SSH                                                |
| Уровни логики                     | 3.3 В, нужен только делитель на одну линию                                                                                         | 3.3 В, то же самое                                                                                                |
| Время старта                      | ~1 с. Модем можно дёргать сразу                                                                                                    | 30–60 с загрузки Linux                                                                                            |
| Потребление                       | десятки мА, deep sleep — микроамперы                                                                                               | ~250–400 мА постоянно                                                                                             |
| Автономка на аккумуляторе         | Да, это её родная среда                                                                                                            | Плохо, Pi 2 съест батарею                                                                                         |
| Роль в [[GROUND Robotic Complex]] | ESP32 отвечает за моторы, батарею и E-Stop, поэтому GSM здесь — **аварийный канал, который работает, даже если Linux на Pi завис** | Pi — «мозг» (ROS, камера), и если она упала, GSM вместе с ней                                                     |
| Библиотеки                        | TinyGSM и PubSubClient — всё готово                                                                                                | pyserial, PPP (`pppd`)                                                                                            |
| Интернет через GSM                | Только GPRS для телеметрии                                                                                                         | Можно поднять PPP и дать Pi 2 интернет (Wi-Fi у неё нет), но 2G — это ~30–80 кбит/с, для видео и `apt` бесполезно |

> [!success] Вердикт
> Учимся на **ESP32**. Pi пригодится позже: она подключается к ESP32 по UART и получает команды, которые пришли по SMS. Сама Pi модемом не владеет. Если модуль всё-таки нужно повесить на Pi, код в [[#Приложение A. Тот же модуль на Raspberry Pi|приложении A]].

---

## 1. Что за модуль и что нужно знать ДО включения

**SIM800L** — это 2G (GSM/GPRS) модем размером с ноготь. Он умеет SMS, голосовые звонки и медленный интернет (GPRS). Управляется текстовыми **AT-командами** по UART. Грубая аналогия из твоего мира: это REST API, только вместо HTTP текстовые строки по проводу. Ты шлёшь `AT+CSQ`, он отвечает `+CSQ: 18,0` и `OK`.

### 1.1 Две версии платы — проверь, какая у тебя

| Плата | Как выглядит | Питание |
|---|---|---|
| **SIM800L (красная/синяя мини, «v1»)** | маленькая, пружинка-антенна, 12 пинов | **3.4–4.4 В напрямую**, 5 В её убьёт |
| **SIM800L EVB v2.0** | крупнее, синяя, 2 ряда пинов с подписями `5V`, `VDD` | есть стабилизатор, можно 5 В; `VDD` — опорное напряжение логики (сюда 3.3 В) |

Дальше гайд написан для **мини-платы**, так как она встречается чаще. Если у тебя EVB v2.0, питай её от 5 В (2 А), на `VDD` подай 3.3 В с ESP32, и делитель на RX тогда не нужен.

### 1.2 Питание — 90% всех проблем

Модуль в покое берёт 10–20 мА, но в момент передачи GSM выдаёт **импульсы до 2 А** (длиной ~0.5 мс, 217 раз в секунду). Если источник не вытягивает такой пик, напряжение проседает, модуль перезагружается, светодиод помигает и погаснет, и так по кругу.

**Что НЕ подходит:**
- ❌ пин `3.3V` ESP32 — мало напряжения и мало тока;
- ❌ пин `VIN/5V` ESP32 напрямую — там ~4.7–5 В (больше максимума 4.4 В), а USB даёт только 500 мА;
- ❌ тонкие длинные провода и макетная плата на линии питания: контакты breadboard под током 2 А дают просадку.

**Что подходит (по убыванию удобства):**
1. ✅ **Li-ion 18650** (3.7–4.2 В) в держателе — идеальное напряжение «из коробки». Бери защищённый аккумулятор, заряжай через модуль TP4056.
2. ✅ **Понижающий DC-DC** (LM2596 / MP1584 / XL4015) от 5–12 В, выставленный **мультиметром на 4.0–4.1 В до подключения модуля**. Этот вариант подойдёт и для батареи робота.
3. ⚠️ Хак: блок 5 В / 2 А → **диод 1N4007** последовательно (падение ~0.7–0.9 В) → получается ~4.1–4.3 В. Работает, но это временное решение.

**Плюс обязательно:** электролитический конденсатор **1000–2200 мкФ** (6.3 В или выше) прямо у пинов `VCC`/`GND` модуля, **соблюдай полярность** (полоска = минус). Он отдаёт ток в пиках, которые не успевает источник.

> [!warning] Общая земля
> GND аккумулятора (или DC-DC), GND модуля и GND ESP32 — это **один** общий минус. Без этого UART не работает, это правило из твоего гайда по ESP32.

### 1.3 Уровни логики

- Модуль работает с логикой **2.8 В**. Его `TXD` выдаёт 2.8 В. Для ESP32 это уверенная «1» (порог ~2.5 В), поэтому **SIM TXD → ESP32 RX подключаем напрямую**.
- `RXD` модуля принимает максимум ~3.1 В, а ESP32 выдаёт 3.3 В. Многие подключают напрямую, и оно живёт, но правильно поставить **делитель напряжения**: `GPIO17 → 1 кОм → RXD модуля → 2 кОм → GND`. Получается 3.3 × 2/3 ≈ **2.2 В**, это надёжная «1» для модуля. Если резистора на 2 кОм нет, поставь два по 1 кОм последовательно. Вариант 10 кОм + 20 кОм тоже работает.

### 1.4 Антенна и SIM-карта

- **Без антенны модуль не зарегистрируется в сети** (или будет слабый сигнал). Пружинку припаяй к пину `NET` или подключи внешнюю антенну к разъёму u.FL.
- SIM-карта **micro-SIM**, вставляется как нарисовано на плате (контактами к плате).
- Подготовь SIM **в телефоне**: **отключи PIN-код**, проверь баланс или пакет SMS, отправь с неё одну SMS вручную.
- Проверь, что в твоей точке **есть 2G**. В Украине GSM 900/1800 у операторов пока работает. В ряде стран 2G уже отключили или отключают (США, Австралия, в Израиле идёт отключение 2G/3G), и там SIM800L просто не найдёт сеть.

### 1.5 Пины мини-платы

```
        ┌─────────────────────────┐
  NET ──┤ антенна          RING   ├── «звонок/SMS» (LOW-импульс)
  VCC ──┤ 3.4–4.4 В        DTR    ├── сон по пину (не используем)
  RST ──┤ сброс, LOW       MIC+   ├── микрофон
  RXD ──┤ ← от ESP32 TX    MIC−   ├──
  TXD ──┤ → к ESP32 RX     SPK+   ├── динамик 8 Ом
  GND ──┤ земля            SPK−   ├──
        └─────────────────────────┘
```

---

## 2. Карта подключения (собери один раз)

Это **отдельный стенд**. UART2 занимает GPIO 16/17, которые в [[ESP32 — детальный гайд основы#0. Единая карта пинов (собери один раз — используй везде)|единой карте]] отданы под DHT11 и ИК-датчик. На время GSM-уроков их отключаем (так же было с LCD).

| SIM800L | ESP32 / источник | Примечание |
|---|---|---|
| VCC | **+ 18650 / DC-DC 4.0 В** | + конденсатор 1000–2200 мкФ у самого модуля |
| GND | **− источника + GND ESP32** | общая земля обязательна |
| TXD | GPIO 16 (RX2) | напрямую |
| RXD | GPIO 17 (TX2) через делитель | 1 кОм последовательно + 2 кОм на GND |
| RST | GPIO 15 | используем как «открытый сток»: LOW = сброс, в покое INPUT |
| RING | GPIO 39 (VN) | опционально, input-only пин, для урока 8 |
| NET | антенна | обязательно |

Для уроков с реакцией используем компоненты из базового набора:

| Компонент | Пин ESP32 |
|---|---|
| Кнопка | GPIO 4 (`INPUT_PULLUP`) |
| PIR HC-SR501 | GPIO 5 |
| Реле IN1 | GPIO 32 (активный LOW) |
| Встроенный LED | GPIO 2 |

```
 18650 (3.7–4.2 В)             SIM800L                   ESP32 DevKit
   (+) ────────────┬────────── VCC
                   ═ 2200 мкФ (+ к VCC)
   (−) ────────────┴────────── GND ───────────────────── GND
                               TXD ───────────────────── GPIO16 (RX2)
                               RXD ──┬──── 1 кОм ─────── GPIO17 (TX2)
                                     └──── 2 кОм ── GND
                               RST ───────────────────── GPIO15
                               NET ── антенна
   ESP32 питается от USB компьютера (как обычно)
```

> [!note] Почему GPIO 15 под RST
> Свободных «обычных» пинов на этом стенде почти не осталось. GPIO 15 — strapping-пин: уровень на нём при загрузке влияет только на вывод boot-лога. Мы держим его в режиме INPUT и тянем в LOW лишь на 200 мс, поэтому загрузке это не мешает. RST у модуля имеет внутреннюю подтяжку, поэтому 3.3 В на него мы никогда не подаём, только «роняем» в землю.

---

## 3. Проект PlatformIO (один раз)

1. VS Code → PlatformIO → **New Project** → Name: `sim800l-lessons`, Board: **Espressif ESP32 Dev Module**, Framework: **Arduino**.
2. `platformio.ini`:

```ini
[env:esp32dev]
platform = espressif32
board = esp32dev
framework = arduino
monitor_speed = 115200
; для ручного ввода AT-команд в мониторе (урок 2)
monitor_echo = yes
monitor_eol = CRLF
monitor_filters = send_on_enter
lib_deps =
    vshymanskyy/TinyGSM
    knolleary/PubSubClient
```

3. Код урока пиши в `src/main.cpp`. С урока 3 появится общий файл `src/gsm_at.h`, и его будем дополнять.

---

# Блок A. Оживляем модуль

## Урок 1 — Питание и светодиод NETLIGHT (без кода)

**Схема:** только питание (18650 или DC-DC на 4.0 В) + конденсатор + антенна + SIM. ESP32 пока не подключаем.

**Смотри на светодиод модуля:**

| Мигание | Значение |
|---|---|
| не горит | нет питания или перепутана полярность |
| **1 раз в секунду** (64 мс / 800 мс) | ищет сеть, не зарегистрирован |
| **1 раз в 3 секунды** (64 мс / 3000 мс) | ✅ **зарегистрирован в сети** |
| часто, ~3 раза в секунду | идёт передача данных GPRS |
| мигает несколько раз, гаснет, снова загорается | ⚠️ **просадка питания → перезагрузка** |

**Проверка:** через 10–30 с мигание переходит на «раз в 3 секунды». Позвони на номер SIM с телефона: должны пойти гудки (трубку никто не возьмёт, это нормально).
**Концепты:** пиковый ток GSM, роль конденсатора, регистрация в сети.

> [!tip] Если модуль в цикле перезагрузок
> Укороти и утолщи провода питания, поставь конденсатор ближе к пинам, проверь напряжение мультиметром **под нагрузкой**. Если питаешь через breadboard, подключи провода питания напрямую к модулю (пайка — [[Solder]]).

---

## Урок 2 — Мост USB ↔ UART: AT-команды руками

Задача — «пробросить» монитор порта прямо в модуль. Всё, что ты печатаешь, уходит в SIM800L, а его ответы приходят тебе. Это главный инструмент отладки на весь курс.

**Схема:** полная карта из раздела 2.

```cpp
#include <Arduino.h>

#define SIM_RX 16
#define SIM_TX 17A

void setup() {
  Serial.begin(115200);                               // USB → компьютер
  Serial2.begin(115200, SERIAL_8N1, SIM_RX, SIM_TX);  // UART2 → модем
  Serial.println("Bridge ready. '~' = Ctrl+Z");
}

void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    Serial2.write(c == '~' ? 0x1A : c);   // '~' заменяем на Ctrl+Z (нужно для SMS)
  }
  while (Serial2.available()) {
    Serial.write(Serial2.read());
  }
}
```

**Введи по очереди** (каждую + Enter):

| Команда | Что ждём | Смысл |
|---|---|---|
| `AT` | `OK` | связь есть. Первые 1–3 раза может не ответить: модуль «ловит» скорость (автобод) |
| `ATI` | `SIM800 R14.18` | модель и версия |
| `AT+CGMR` | `Revision:1418B05SIM800L24` | версия прошивки |
| `AT+CPIN?` | `+CPIN: READY` | SIM вставлена, PIN не нужен |
| `AT+CCID` | 19–20 цифр | номер SIM-карты (ICCID) |
| `AT+CSQ` | `+CSQ: 18,0` | уровень сигнала (0–31, 99 = нет) |
| `AT+CREG?` | `+CREG: 0,1` | регистрация: `1` дом, `5` роуминг, `2` поиск, `3` отказ |
| `AT+COPS?` | `+COPS: 0,0,"Kyivstar"` | оператор |
| `AT+CBC` | `+CBC: 0,85,4012` | заряд %, напряжение в мВ |

**Первая SMS руками:**
```
AT+CMGF=1
AT+CMGS="+380XXXXXXXXX"
> Hello from SIM800L~
```
После `AT+CMGS` модуль ответит приглашением `>`. Напечатай текст и в конце `~` (это Ctrl+Z), затем Enter. Через пару секунд придёт `+CMGS: 12` и `OK`.

**Проверка:** на всё есть осмысленные ответы, SMS пришла на телефон.
**Концепты:** UART, AT-команды, `OK`/`ERROR`, автобод, Ctrl+Z как «отправить».

> [!note] Мусор вместо ответов?
> Скорость «не поймалась». Отправь `AT` 3–5 раз подряд. Можно зафиксировать скорость навсегда: `AT+IPR=115200`, затем `AT&W` (сохранить).

---

## Урок 3 — Диагностика из кода: общий файл `gsm_at.h`

Руками хорошо, но программа должна сама отправить команду, **дождаться нужного ответа или таймаута** и разобрать результат. Эту обвязку напишем один раз и будем подключать во всех уроках.

Создай **`src/gsm_at.h`**:

```cpp
#pragma once
#include <Arduino.h>

#define SIM_RX   16      // ESP32 RX2  ← TXD модуля
#define SIM_TX   17      // ESP32 TX2  → RXD модуля (через делитель)
#define SIM_RST  15      // → RST модуля (LOW = сброс)
#define SIM_BAUD 115200
#define sim Serial2

// Ждём, пока в ответе появится `expect` (или ERROR). Возвращаем всё, что пришло.
// Строку ждём до конца (\n), чтобы не обрезать "+HTTPACTION: 0,200,123".
// Исключение — приглашение '>' у SMS: после него перевода строки нет.
inline String waitFor(const char* expect, uint32_t timeoutMs) {
  String resp;
  uint32_t start = millis();
  bool isPrompt = strcmp(expect, ">") == 0;
  while (millis() - start < timeoutMs) {
    while (sim.available()) resp += (char)sim.read();
    int p = resp.indexOf(expect);
    if (p >= 0 && (isPrompt || resp.indexOf('\n', p) >= 0)) break;
    int e = resp.indexOf("ERROR");
    if (e >= 0 && resp.indexOf('\n', e) >= 0) break;
    delay(1);
  }
  resp.trim();
  return resp;
}

// Отправить команду и дождаться ответа
inline String sendAT(const String& cmd, const char* expect = "OK", uint32_t timeoutMs = 2000) {
  while (sim.available()) sim.read();     // выбросить старый мусор из буфера
  sim.println(cmd);
  return waitFor(expect, timeoutMs);
}

inline bool atOk(const String& cmd, uint32_t timeoutMs = 2000) {
  return sendAT(cmd, "OK", timeoutMs).indexOf("OK") >= 0;
}

// n-я строка в кавычках: quoted("+CLIP: \"+380...\",145", 0) → "+380..."
inline String quoted(const String& s, int n) {
  int from = 0;
  for (int i = 0; i <= n; i++) {
    int a = s.indexOf('"', from);      if (a < 0) return "";
    int b = s.indexOf('"', a + 1);     if (b < 0) return "";
    if (i == n) return s.substring(a + 1, b);
    from = b + 1;
  }
  return "";
}

// Неблокирующее чтение строк от модема (для URC: RING, +CMT, +CLIP...)
inline bool simReadLine(String& out) {
  static String buf;
  while (sim.available()) {
    char c = sim.read();
    if (c == '\r') continue;
    if (c == '\n') {
      if (buf.length()) { out = buf; buf = ""; return true; }
      continue;
    }
    buf += c;
  }
  return false;
}

// Аппаратный сброс: RST в LOW на 200 мс, потом отпускаем (подтяжка внутри модуля)
inline void simReset() {
  pinMode(SIM_RST, OUTPUT);
  digitalWrite(SIM_RST, LOW);
  delay(200);
  pinMode(SIM_RST, INPUT);
  delay(3000);                           // модулю нужно ~3 с на загрузку
}

inline bool simBegin() {
  sim.setRxBufferSize(1024);             // по умолчанию 256 — мало для HTTP-ответов
  sim.begin(SIM_BAUD, SERIAL_8N1, SIM_RX, SIM_TX);
  simReset();
  for (int i = 0; i < 10; i++) {         // автобод: несколько AT для синхронизации
    if (atOk("AT", 500)) {
      atOk("ATE0");                      // выключить эхо команд — проще парсить
      return true;
    }
    delay(300);
  }
  return false;
}

inline bool waitNetwork(uint32_t timeoutMs = 60000) {
  uint32_t start = millis();
  while (millis() - start < timeoutMs) {
    String r = sendAT("AT+CREG?");
    if (r.indexOf(",1") >= 0 || r.indexOf(",5") >= 0) return true;   // дом / роуминг
    delay(1000);
  }
  return false;
}

// "+CSQ: 18,0" → -77 dBm (0 = нет данных)
inline int signalDbm() {
  String r = sendAT("AT+CSQ");
  int p = r.indexOf("+CSQ: ");
  if (p < 0) return 0;
  int rssi = r.substring(p + 6).toInt();
  return rssi == 99 ? 0 : -113 + 2 * rssi;
}

// "+CBC: 0,85,4012" → 4012 мВ
inline int batteryMv() {
  String r = sendAT("AT+CBC");
  return r.substring(r.lastIndexOf(',') + 1).toInt();
}
```

`src/main.cpp`:

```cpp
#include <Arduino.h>
#include "gsm_at.h"

void setup() {
  Serial.begin(115200);
  Serial.println("Starting modem...");

  if (!simBegin()) { Serial.println("❌ Модем не отвечает — проверь RX/TX, землю, питание"); return; }
  Serial.println(sendAT("ATI"));

  String pin = sendAT("AT+CPIN?");
  if (pin.indexOf("READY") < 0) { Serial.println("❌ SIM: " + pin); return; }

  Serial.print("Регистрация в сети");
  if (!waitNetwork()) { Serial.println(" ❌ нет сети (антенна? 2G?)"); return; }
  Serial.println(" ✅");

  Serial.println(sendAT("AT+COPS?"));
  Serial.printf("Сигнал: %d dBm\n", signalDbm());
  Serial.printf("Питание модуля: %d мВ\n", batteryMv());

  // Время из сети (работает не у всех операторов; требует перезагрузки модуля)
  atOk("AT+CLTS=1");
  atOk("AT&W");
  Serial.println(sendAT("AT+CCLK?"));
}

void loop() {
  static uint32_t t = 0;
  if (millis() - t > 5000) {
    t = millis();
    Serial.printf("RSSI %d dBm | VBAT %d мВ\n", signalDbm(), batteryMv());
  }
}
```

**Проверка:** в мониторе по шагам видно `✅`, затем раз в 5 с печатается сигнал и напряжение. Прикрой антенну рукой — dBm упадёт.

| dBm | Оценка |
|---|---|
| > −70 | отлично |
| −70 … −85 | нормально |
| −85 … −100 | слабо, SMS пройдут, GPRS будет рваться |
| < −100 | почти нет связи |

**Концепты:** таймауты, парсинг ответов, `+CREG` / `+CSQ` / `+CBC`, аппаратный сброс.

> [!tip] Следи за VBAT
> Если в момент регистрации напряжение падает ниже ~3.5 В, модуль скажет в UART `UNDER-VOLTAGE WARNNING` (да, с опечаткой в прошивке) и может выключиться. Это прямой сигнал, что проблема в питании. Выше 4.3 В будет `OVER-VOLTAGE WARNNING`.

---

# Блок B. SMS

## Урок 4 — Отправка SMS по кнопке

**Схема:** + кнопка на GPIO 4 (второй контакт на GND).

Сначала **добавь в `gsm_at.h`** функцию отправки. Она пригодится во всех следующих уроках:

```cpp
// Отправка SMS латиницей (GSM-алфавит, до 160 символов)
inline bool sendSMS(const String& number, const String& text) {
  if (!atOk("AT+CMGF=1")) return false;          // текстовый режим
  atOk("AT+CSCS=\"GSM\"");                       // кодировка
  String r = sendAT("AT+CMGS=\"" + number + "\"", ">", 5000);
  if (r.indexOf('>') < 0) return false;          // не дождались приглашения
  sim.print(text);
  sim.write(0x1A);                               // Ctrl+Z = «отправить»
  r = waitFor("+CMGS:", 60000);                  // отправка до 60 с
  return r.indexOf("+CMGS:") >= 0;
}
```

`src/main.cpp`:

```cpp
#include <Arduino.h>
#include "gsm_at.h"

#define BUTTON 4
const char OWNER[] = "+380XXXXXXXXX";   // твой номер

void setup() {
  Serial.begin(115200);
  pinMode(BUTTON, INPUT_PULLUP);
  if (!simBegin() || !waitNetwork()) { Serial.println("❌ модем/сеть"); return; }
  Serial.println("✅ Готов. Нажми кнопку");
}

void loop() {
  static bool last = HIGH;
  bool now = digitalRead(BUTTON);
  if (last == HIGH && now == LOW) {               // фронт нажатия
    delay(30);                                    // антидребезг
    String text = "Button pressed! Uptime: " + String(millis() / 1000) +
                  " s, RSSI: " + String(signalDbm()) + " dBm";
    Serial.println(sendSMS(OWNER, text) ? "✅ SMS отправлена" : "❌ ошибка SMS");
  }
  last = now;
}
```

**Проверка:** нажал кнопку → через 3–10 с пришла SMS с аптаймом и уровнем сигнала.
**Концепты:** текстовый режим `AT+CMGF=1`, приглашение `>`, Ctrl+Z, `+CMGS` = подтверждение от сети.

> [!warning] SMS стоят денег
> Не отправляй SMS в `loop()` без условия. Одна ошибка в логике — и за минуту уйдёт сотня SMS. Пока отлаживаешь, всегда ставь фронт или флаг.

---

## Урок 5 — Приём SMS

Есть два способа, и оба нужно знать.

**Способ А — «push» (просто):** `AT+CNMI=2,2,0,0,0`. Модуль сразу печатает входящую SMS в UART и никуда её не сохраняет:
```
+CMT: "+380501234567","","26/09/28,14:05:11+12"
Hello robot
```

```cpp
#include <Arduino.h>
#include "gsm_at.h"

void setup() {
  Serial.begin(115200);
  if (!simBegin() || !waitNetwork()) { Serial.println("❌ модем/сеть"); return; }
  atOk("AT+CMGF=1");
  atOk("AT+CNMI=2,2,0,0,0");     // входящие SMS → сразу в UART
  atOk("AT+CMGD=1,4");           // очистить память SIM от старых SMS
  Serial.println("✅ Жду SMS...");
}

void loop() {
  static String from;
  String line;
  if (simReadLine(line)) {
    if (line.startsWith("+CMT:")) {
      from = quoted(line, 0);                 // номер отправителя
    } else if (from.length()) {               // следующая строка — текст
      Serial.printf("📩 От %s: %s\n", from.c_str(), line.c_str());
      from = "";
    }
  }
}
```

**Способ Б — «хранить и опрашивать» (надёжно):** `AT+CNMI=2,1,0,0,0`. SMS сохраняется в память SIM, в UART приходит только уведомление `+CMTI: "SM",3`. Программа сама периодически читает непрочитанные сообщения:

```cpp
// Добавь в gsm_at.h — пригодится в капстоуне
typedef void (*SmsHandler)(const String& from, const String& text);

inline void pollSms(SmsHandler handler) {
  String r = sendAT("AT+CMGL=\"REC UNREAD\"", "OK", 5000);
  int pos = 0;
  bool any = false;
  while ((pos = r.indexOf("+CMGL:", pos)) >= 0) {
    int eol  = r.indexOf('\n', pos);
    int next = r.indexOf("\r\n", eol + 1);
    if (eol < 0 || next < 0) break;
    String header = r.substring(pos, eol);            // +CMGL: 1,"REC UNREAD","+380...",...
    String text   = r.substring(eol + 1, next);
    text.trim();
    handler(quoted(header, 1), text);                 // 0 = статус, 1 = номер
    any = true;
    pos = next;
  }
  if (any) atOk("AT+CMGD=1,1");                       // удалить все прочитанные
}
```

| | Push (`2,2`) | Хранить и опрашивать (`2,1`) |
|---|---|---|
| Сложность | минимальная | чуть больше |
| Если ESP32 занята (HTTP 30 с) | **SMS потеряется** | лежит в памяти и дождётся |
| Переполнение памяти SIM | не бывает | нужно удалять (`AT+CMGD`) |

**Проверка:** отправь SMS на номер модуля, текст появится в мониторе с номером отправителя.
**Концепты:** URC (unsolicited result code — «событие», которое модуль шлёт без запроса), хранение SMS, `AT+CMGL` / `AT+CMGD`.

---

## Урок 6 — Управление реле по SMS (+ белый список)

**Схема:** + реле IN1 на GPIO 32 (питание реле 5 В от VIN ESP32, активный LOW).

Команды: `RELAY ON`, `RELAY OFF`, `STATUS`. Ответ всегда приходит SMS-кой. **Чужие номера игнорируем** — иначе любой, кто узнает номер SIM, сможет управлять твоим железом.

```cpp
#include <Arduino.h>
#include "gsm_at.h"

#define RELAY 32
const char* ALLOWED[] = { "+380XXXXXXXXX" };   // белый список

bool relayOn = false;

bool isAllowed(const String& num) {
  for (auto a : ALLOWED) if (num == a) return true;
  return false;
}

void setRelay(bool on) {
  relayOn = on;
  digitalWrite(RELAY, on ? LOW : HIGH);   // активный LOW
}

void onSms(const String& from, const String& textRaw) {
  Serial.printf("📩 %s: %s\n", from.c_str(), textRaw.c_str());
  if (!isAllowed(from)) { Serial.println("⛔ чужой номер — игнор"); return; }

  String cmd = textRaw;
  cmd.trim();
  cmd.toUpperCase();

  if (cmd == "RELAY ON")       { setRelay(true);  sendSMS(from, "Relay: ON"); }
  else if (cmd == "RELAY OFF") { setRelay(false); sendSMS(from, "Relay: OFF"); }
  else if (cmd == "STATUS") {
    String s = "Relay: " + String(relayOn ? "ON" : "OFF") +
               "\nRSSI: " + String(signalDbm()) + " dBm" +
               "\nVBAT: " + String(batteryMv()) + " mV" +
               "\nUptime: " + String(millis() / 1000) + " s";
    sendSMS(from, s);
  }
  else sendSMS(from, "Unknown. Use: RELAY ON | RELAY OFF | STATUS");
}

void setup() {
  Serial.begin(115200);
  pinMode(RELAY, OUTPUT);
  setRelay(false);
  if (!simBegin() || !waitNetwork()) { Serial.println("❌ модем/сеть"); return; }
  atOk("AT+CMGF=1");
  atOk("AT+CNMI=2,1,0,0,0");   // способ Б: храним и опрашиваем
  Serial.println("✅ Жду команды");
}

void loop() {
  static uint32_t t = 0;
  if (millis() - t > 3000) {   // опрос раз в 3 с
    t = millis();
    pollSms(onSms);
  }
}
```

**Проверка:** с разрешённого номера `relay on` → реле щёлкнуло, пришёл ответ. С чужого номера модуль молчит.
**Концепты:** командный протокол, нормализация ввода (`trim` / `toUpperCase`), белый список как минимальная авторизация.

> [!note] Безопасность
> Номер отправителя в SMS можно подделать (SMS-спуфинг), хоть это и нетривиально. Для учебного реле белого списка хватает. Для чего-то серьёзного добавь PIN в текст команды: `1234 RELAY ON`.

---

## Урок 7 — Кириллица в SMS (UCS2)

GSM-алфавит — это латиница. Чтобы отправить «Привет», SMS шлётся в кодировке **UCS2** (UTF-16BE, записанный hex-строкой). Каждый символ — 4 hex-цифры, **максимум 70 символов** в SMS.

`П` (U+041F) → `041F`, `р` → `0440` … Номер телефона в этом режиме тоже кодируется в UCS2!

```cpp
// Добавь в gsm_at.h
inline String toUcs2Hex(const String& utf8) {
  String out;
  char hex[5];
  for (size_t i = 0; i < utf8.length();) {
    uint8_t c = utf8[i];
    uint16_t cp;
    if (c < 0x80)                { cp = c; i += 1; }
    else if ((c & 0xE0) == 0xC0) { cp = ((c & 0x1F) << 6) | (utf8[i + 1] & 0x3F); i += 2; }
    else if ((c & 0xF0) == 0xE0) { cp = ((c & 0x0F) << 12) | ((utf8[i + 1] & 0x3F) << 6) | (utf8[i + 2] & 0x3F); i += 3; }
    else                         { cp = '?'; i += 4; }   // эмодзи UCS2 не умеет
    sprintf(hex, "%04X", cp);
    out += hex;
  }
  return out;
}

inline bool sendSMSUnicode(const String& number, const String& text) {
  atOk("AT+CMGF=1");
  atOk("AT+CSCS=\"UCS2\"");
  atOk("AT+CSMP=17,167,0,8");                     // DCS=8 → UCS2
  String r = sendAT("AT+CMGS=\"" + toUcs2Hex(number) + "\"", ">", 5000);
  bool ok = false;
  if (r.indexOf('>') >= 0) {
    sim.print(toUcs2Hex(text));
    sim.write(0x1A);
    ok = waitFor("+CMGS:", 60000).indexOf("+CMGS:") >= 0;
  }
  atOk("AT+CSCS=\"GSM\"");                        // вернуть обычный режим,
  atOk("AT+CSMP=17,167,0,0");                     // иначе sendSMS() сломается
  return ok;
}
```

В `main.cpp` урока 4 замени вызов на:
```cpp
sendSMSUnicode(OWNER, "Кнопку нажали! Аптайм: " + String(millis() / 1000) + " с");
```

**Проверка:** на телефон пришла SMS кириллицей без «кракозябр».
**Концепты:** кодировки (UTF-8 в исходнике → UCS2 в эфире), DCS, лимит 70 символов.

> [!tip] Задание
> Входящие SMS на кириллице в режиме `GSM` приходят мусором. Включи `AT+CSCS="UCS2"`, и текст придёт hex-строкой. Напиши обратную функцию `fromUcs2Hex()` (hex → UTF-16 → UTF-8). Учти, что номер отправителя тогда тоже будет в hex.

---

# Блок C. Звонки

## Урок 8 — «Бесплатный пульт»: звонок-сброс + тревожный звонок

**Идея 1 (входящий):** звонишь на модуль с разрешённого номера → модуль определяет номер (`+CLIP`), **сбрасывает** вызов (`ATH`, поэтому ты не платишь) и переключает реле.
**Идея 2 (исходящий):** PIR видит движение → модуль звонит тебе. Ты видишь, кто звонит, и знаешь, что это тревога.

**Схема:** реле GPIO 32, PIR GPIO 5 (питание 5 В). RING → GPIO 39 опционально.

```cpp
#include <Arduino.h>
#include "gsm_at.h"

#define RELAY 32
#define PIR   5
const char OWNER[] = "+380XXXXXXXXX";

bool relayOn = false;
uint32_t lastAlarm = 0;
bool inCall = false;
uint32_t callStart = 0;

void setup() {
  Serial.begin(115200);
  pinMode(RELAY, OUTPUT); digitalWrite(RELAY, HIGH);
  pinMode(PIR, INPUT);
  if (!simBegin() || !waitNetwork()) { Serial.println("❌ модем/сеть"); return; }
  atOk("AT+CLIP=1");            // показывать номер звонящего
  Serial.println("✅ Позвони мне или помаши рукой перед PIR");
}

void loop() {
  // --- входящие события ---
  String line;
  if (simReadLine(line)) {
    Serial.println("<< " + line);
    if (line.startsWith("+CLIP:")) {             // +CLIP: "+380...",145,"",0,"",0
      String num = quoted(line, 0);
      sendAT("ATH");                             // сбросить — звонок бесплатный
      if (num == OWNER) {
        relayOn = !relayOn;
        digitalWrite(RELAY, relayOn ? LOW : HIGH);
        Serial.printf("🔁 Реле: %s\n", relayOn ? "ON" : "OFF");
      }
    }
    if (line.indexOf("NO CARRIER") >= 0 || line.indexOf("BUSY") >= 0 ||
        line.indexOf("NO ANSWER") >= 0) {
      inCall = false;                            // абонент сбросил / не ответил
    }
  }

  // --- тревога по PIR (не чаще раза в 2 минуты) ---
  if (digitalRead(PIR) == HIGH && !inCall && millis() - lastAlarm > 120000) {
    lastAlarm = millis();
    Serial.println("🚨 Движение! Звоню владельцу");
    sendAT(String("ATD") + OWNER + ";", "OK", 5000);   // ';' = голосовой вызов
    inCall = true;
    callStart = millis();
  }

  // --- ограничиваем исходящий звонок 20 секундами ---
  if (inCall && millis() - callStart > 20000) {
    sendAT("ATH");
    inCall = false;
  }
}
```

**Проверка:** позвонил → вызов сброшен через 1–2 гудка, реле переключилось. Помахал рукой перед PIR → через ~5 с телефон звонит с номера модуля.
**Концепты:** `RING` / `+CLIP` (URC о звонке), `ATD…;` / `ATH` / `ATA`, «звонок-сигнал» как бесплатный канал.

> [!note] Голос
> Можно подключить электретный микрофон к `MIC+/MIC−` и динамик 8 Ом к `SPK+/SPK−`, ответить на звонок `ATA`, и будет настоящий телефон. Для робота это «послушать, что вокруг». Опционально, в курс не входит.

> [!tip] Пин RING
> При входящем звонке или SMS пин `RING` падает в LOW. Если подключить его к GPIO 39, ESP32 может спать и просыпаться только по звонку (`esp_sleep_enable_ext0_wakeup(GPIO_NUM_39, 0)`). Это основа автономного трекера на батарейке.

---

# Блок D. Мобильный интернет (GPRS)

## Урок 9 — GPRS + HTTP GET

GPRS — это медленный интернет (реально 20–80 кбит/с). Для JSON-телеметрии хватает с запасом. Сценарий у SIM800L встроенный: **открыть «носитель» (bearer) → HTTP-сессия → запрос → прочитать ответ → закрыть**.

**APN** (точка доступа) у операторов Украины: `internet` (Київстар, Vodafone, lifecell). Логин и пароль пустые.

**Добавь в `gsm_at.h`:**

```cpp
// Открыть GPRS-«носитель» №1 (до 85 с)
inline bool gprsOpen(const char* apn) {
  atOk("AT+SAPBR=3,1,\"Contype\",\"GPRS\"");
  atOk(String("AT+SAPBR=3,1,\"APN\",\"") + apn + "\"");
  if (sendAT("AT+SAPBR=2,1").indexOf("+SAPBR: 1,1") >= 0) return true;   // уже открыт
  return atOk("AT+SAPBR=1,1", 85000);
}

inline void gprsClose() { sendAT("AT+SAPBR=0,1", "OK", 10000); }

// HTTP-запрос. method: 0 = GET, 1 = POST. Возвращает HTTP-статус (или 6xx — ошибка модуля)
inline int httpRequest(int method, const String& url, const String& body, String& response) {
  sendAT("AT+HTTPTERM");                                  // на случай незакрытой сессии
  if (!atOk("AT+HTTPINIT")) return -1;
  atOk("AT+HTTPPARA=\"CID\",1");
  atOk("AT+HTTPPARA=\"URL\",\"" + url + "\"");

  if (method == 1) {
    atOk("AT+HTTPPARA=\"CONTENT\",\"application/json\"");
    sendAT("AT+HTTPDATA=" + String(body.length()) + ",10000", "DOWNLOAD", 5000);
    sim.print(body);                                      // тело запроса
    waitFor("OK", 10000);
  }

  String r = sendAT("AT+HTTPACTION=" + String(method), "+HTTPACTION:", 60000);
  int p = r.indexOf("+HTTPACTION:");
  int status = -1;
  if (p >= 0) status = r.substring(r.indexOf(',', p) + 1).toInt();

  response = "";
  if (status > 0 && status < 600) {
    String rd = sendAT("AT+HTTPREAD", "OK", 10000);       // +HTTPREAD: N \r\n <данные> \r\n OK
    int s = rd.indexOf('\n', rd.indexOf("+HTTPREAD:"));
    int e = rd.lastIndexOf("OK");
    if (s >= 0 && e > s) { response = rd.substring(s + 1, e); response.trim(); }
  }
  sendAT("AT+HTTPTERM");
  return status;
}
```

`src/main.cpp`:

```cpp
#include <Arduino.h>
#include "gsm_at.h"

const char APN[] = "internet";

void setup() {
  Serial.begin(115200);
  if (!simBegin() || !waitNetwork()) { Serial.println("❌ модем/сеть"); return; }

  Serial.print("GPRS...");
  if (!gprsOpen(APN)) { Serial.println(" ❌ (APN? баланс? интернет на тарифе?)"); return; }
  Serial.println(" ✅ " + sendAT("AT+SAPBR=2,1"));   // покажет выданный IP

  String resp;
  int status = httpRequest(0, "http://httpbin.org/ip", "", resp);
  Serial.printf("HTTP %d\n%s\n", status, resp.c_str());
}

void loop() {}
```

**Проверка:** `HTTP 200` и JSON вида `{"origin": "178.x.x.x"}` — это публичный IP оператора, через NAT которого ты вышел в интернет. Во время запроса светодиод модуля мигает часто.

| Код `+HTTPACTION` | Значение |
|---|---|
| 200 | ✅ успех |
| 601 | ошибка сети: GPRS не открыт, неверный APN |
| 603 | ошибка DNS |
| 604 | стек занят (предыдущий запрос не закрыт) |

**Концепты:** bearer / APN, NAT оператора, HTTP-сессия внутри модема, 6xx-коды SIM800L.

> [!warning] HTTPS
> У SIM800L есть `AT+HTTPSSL=1`, но TLS там старый и зависит от прошивки: с современными сайтами обычно не работает. Для учёбы используем **только HTTP**. Для продакшна — шлюз на своём сервере или модуль новее (SIM7600 / A7670 — 4G, нормальный TLS).

---

## Урок 10 — POST телеметрии на свой .NET-сервер

ESP32 раз в минуту шлёт JSON: `{"device":"esp32-gsm","rssi":-71,"batteryMv":4012,"uptime":3600}`.

> [!important] Сервер должен быть доступен из интернета
> В отличие от [[ESP32 - продвинутый гайд#Этап 2. IoT Foundation (1 неделя)|Этапа 2]], где ESP32 и ПК были в одной Wi-Fi сети, модем выходит в интернет **через оператора**. Адрес `192.168.0.100` для него не существует.
> Варианты:
> 1. **Для проверки за 1 минуту:** [webhook.site](https://webhook.site) выдаёт уникальный URL. Используй его с `http://` и увидишь пришедший JSON прямо в браузере.
> 2. **Свой сервер:** VPS (любой за $4–5) или проброс порта на роутере при белом IP.

**ESP32 — `src/main.cpp`:**

```cpp
#include <Arduino.h>
#include "gsm_at.h"

const char APN[] = "internet";
const char URL[] = "http://webhook.site/твой-uuid";   // или http://<твой-сервер>:5000/api/telemetry

void setup() {
  Serial.begin(115200);
  if (!simBegin() || !waitNetwork() || !gprsOpen(APN)) { Serial.println("❌ старт"); return; }
  Serial.println("✅ Онлайн");
}

void loop() {
  static uint32_t t = 0;
  if (millis() - t < 60000 && t != 0) return;
  t = millis();

  if (!gprsOpen(APN)) { Serial.println("❌ GPRS потерян"); return; }   // переподключение

  String json = "{\"device\":\"esp32-gsm\",\"rssi\":" + String(signalDbm()) +
                ",\"batteryMv\":" + String(batteryMv()) +
                ",\"uptime\":" + String(millis() / 1000) + "}";
  String resp;
  int status = httpRequest(1, URL, json, resp);
  Serial.printf("POST %s → %d\n", json.c_str(), status);
}
```

**.NET — минимальный приёмник (Minimal API):**

```csharp
var app = WebApplication.Create(args);

app.MapPost("/api/telemetry", (Telemetry t, ILogger<Program> log) =>
{
    log.LogInformation("{Device}: rssi={Rssi} dBm, bat={Bat} mV, up={Up} s",
        t.Device, t.Rssi, t.BatteryMv, t.Uptime);
    return Results.Ok();
});

app.Run("http://0.0.0.0:5000");

record Telemetry(string Device, int Rssi, int BatteryMv, long Uptime);
```

**Проверка:** раз в минуту на webhook.site (или в логе .NET) появляется JSON, а в мониторе ESP32 — `→ 200`.
**Концепты:** POST через `AT+HTTPDATA`, публичная доступность сервера, переподключение GPRS.

> [!tip] Трафик
> Один такой POST — это ~0.5–1 КБ с заголовками и TCP. Раз в минуту выходит ~40 МБ в месяц. Проверь пакет на SIM, а для батарейных проектов шли раз в 5–15 минут.

---

## Урок 11 — TinyGSM + MQTT через GPRS

Писать AT-обвязку руками полезно, чтобы понять, как всё устроено. Но в реальных проектах берут **TinyGSM**. Библиотека превращает модем в обычный `Client` (как `WiFiClient`), и поверх него работает **PubSubClient** — тот же MQTT, что в Этапе 2. Код почти такой же, как у тебя с Wi-Fi.

> Этот урок **не использует `gsm_at.h`**: TinyGSM сама управляет модемом.

**Брокер:** нужен публичный. Для учёбы — `test.mosquitto.org:1883` (без пароля, **всё видно всем**, поэтому используй уникальный префикс топиков). Для своего RabbitMQ из Этапа 2 нужен VPS или проброс порта 1883.

```cpp
#define TINY_GSM_MODEM_SIM800        // ДО include — выбор модема
#define TINY_GSM_RX_BUFFER 1024
#include <Arduino.h>
#include <TinyGsmClient.h>
#include <PubSubClient.h>

#define SIM_RX 16
#define SIM_TX 17
#define RELAY  32

const char APN[]        = "internet";
const char BROKER[]     = "test.mosquitto.org";
const char TOPIC_TELE[] = "yk-robot/esp32gsm/telemetry";   // придумай свой префикс
const char TOPIC_CMD[]  = "yk-robot/esp32gsm/cmd";

TinyGsm modem(Serial2);
TinyGsmClient gsmClient(modem);
PubSubClient mqtt(gsmClient);

void onMessage(char* topic, byte* payload, unsigned int len) {
  String msg;
  for (unsigned int i = 0; i < len; i++) msg += (char)payload[i];
  Serial.printf("📥 [%s] %s\n", topic, msg.c_str());
  if (msg == "RELAY ON")  digitalWrite(RELAY, LOW);
  if (msg == "RELAY OFF") digitalWrite(RELAY, HIGH);
}

bool ensureConnected() {
  if (!modem.isNetworkConnected()) {
    Serial.println("… сеть");
    if (!modem.waitForNetwork(60000L)) return false;
  }
  if (!modem.isGprsConnected()) {
    Serial.println("… GPRS");
    if (!modem.gprsConnect(APN, "", "")) return false;
  }
  if (!mqtt.connected()) {
    Serial.println("… MQTT");
    String id = "esp32-gsm-" + String((uint32_t)ESP.getEfuseMac(), HEX);
    if (!mqtt.connect(id.c_str())) return false;
    mqtt.subscribe(TOPIC_CMD);
    Serial.println("✅ MQTT подключен");
  }
  return true;
}

void setup() {
  Serial.begin(115200);
  pinMode(RELAY, OUTPUT); digitalWrite(RELAY, HIGH);
  Serial2.begin(115200, SERIAL_8N1, SIM_RX, SIM_TX);
  delay(3000);

  Serial.println("Модем: перезапуск...");
  modem.restart();
  Serial.println(modem.getModemInfo());

  mqtt.setServer(BROKER, 1883);
  mqtt.setCallback(onMessage);
  mqtt.setKeepAlive(60);           // реже пинги → меньше трафика
}

void loop() {
  if (!ensureConnected()) { delay(5000); return; }
  mqtt.loop();

  static uint32_t t = 0;
  if (millis() - t > 30000) {
    t = millis();
    int csq = modem.getSignalQuality();
    String json = "{\"rssi\":" + String(-113 + 2 * csq) +
                  ",\"batteryMv\":" + String(modem.getBattVoltage()) +
                  ",\"uptime\":" + String(millis() / 1000) + "}";
    mqtt.publish(TOPIC_TELE, json.c_str());
    Serial.println("📤 " + json);
  }
}
```

**Проверка на ПК** (mosquitto-clients или GUI [MQTT Explorer](https://mqtt-explorer.com)):
```bash
mosquitto_sub -h test.mosquitto.org -t "yk-robot/#" -v
mosquitto_pub -h test.mosquitto.org -t "yk-robot/esp32gsm/cmd" -m "RELAY ON"
```

**Проверка:** телеметрия приходит раз в 30 с, команда из `mosquitto_pub` щёлкает реле. Робот управляется **откуда угодно**, где есть GSM, без Wi-Fi.
**Концепты:** абстракция `Client` (Wi-Fi и GSM взаимозаменяемы), переподключение по слоям (сеть → GPRS → MQTT), публичный брокер.

---

# Блок E. Надёжность

## Урок 12 — Машина состояний, авто-восстановление и сон

GSM ненадёжен по природе: сеть пропадает, GPRS отваливается, модуль может «зависнуть». Код из уроков выше в `setup()` делает «подключись или умри». В реальном устройстве нужен **цикл восстановления**.

```
        ┌──────────┐  нет ответа на AT  ┌──────────────┐
  ──►   │   BOOT   │ ─────────────────► │  HARD_RESET  │ ──┐
        └────┬─────┘                    └──────────────┘   │
             │ OK                              ▲           │
        ┌────▼─────┐   SIM не READY            │           │
        │ WAIT_SIM │ ──────────────────────────┤           │
        └────┬─────┘                           │           │
             │ READY                           │           │
        ┌────▼─────┐   нет сети 60 с           │           │
        │ WAIT_NET │ ──────────────────────────┘           │
        └────┬─────┘                                       │
             │ CREG 1/5                                    │
        ┌────▼─────┐   3 ошибки подряд → HARD_RESET        │
        │  READY   │ ◄─────────────────────────────────────┘
        └──────────┘   (раз в 30 с проверка CREG)
```

```cpp
#include <Arduino.h>
#include "gsm_at.h"

enum State { BOOT, WAIT_SIM, WAIT_NET, READY, HARD_RESET };
State state = BOOT;
uint32_t stateSince = 0;
int failures = 0;

void go(State s) {
  const char* names[] = { "BOOT", "WAIT_SIM", "WAIT_NET", "READY", "HARD_RESET" };
  Serial.printf("[GSM] %s → %s\n", names[state], names[s]);
  state = s;
  stateSince = millis();
}

void gsmTick() {
  uint32_t inState = millis() - stateSince;
  switch (state) {
    case BOOT:
      if (atOk("AT", 500)) { atOk("ATE0"); atOk("AT+CMGF=1"); go(WAIT_SIM); }
      else if (inState > 10000) go(HARD_RESET);
      break;

    case WAIT_SIM:
      if (sendAT("AT+CPIN?").indexOf("READY") >= 0) go(WAIT_NET);
      else if (inState > 15000) go(HARD_RESET);
      break;

    case WAIT_NET: {
      String r = sendAT("AT+CREG?");
      if (r.indexOf(",1") >= 0 || r.indexOf(",5") >= 0) { failures = 0; go(READY); }
      else if (inState > 60000) go(HARD_RESET);
      break;
    }

    case READY:
      if (inState > 30000) {                       // раз в 30 с — «жив ли?»
        stateSince = millis();
        String r = sendAT("AT+CREG?");
        bool ok = r.indexOf(",1") >= 0 || r.indexOf(",5") >= 0;
        failures = ok ? 0 : failures + 1;
        if (failures >= 3) go(HARD_RESET);
      }
      break;

    case HARD_RESET:
      simReset();                                  // RST в LOW → загрузка заново
      go(BOOT);
      break;
  }
}

void setup() {
  Serial.begin(115200);
  sim.setRxBufferSize(1024);
  sim.begin(SIM_BAUD, SERIAL_8N1, SIM_RX, SIM_TX);
  go(BOOT);
}

void loop() {
  static uint32_t t = 0;
  if (millis() - t > 1000) { t = millis(); gsmTick(); }   // шаг автомата раз в секунду
  // ... здесь твоя логика, если state == READY
}
```

**Проверка:** на ходу вытащи антенну → через ~1.5 мин `READY → HARD_RESET → BOOT → … → WAIT_NET`. Верни антенну → снова `READY`. Отключи и подключи питание модуля — автомат поднимет его сам.

**Экономия энергии:**

| Команда | Эффект |
|---|---|
| `AT+CSCLK=2` | авто-сон, когда UART молчит. Модуль остаётся в сети и принимает звонки/SMS. **Первый символ после сна теряется** — шли `AT` дважды |
| `AT+CFUN=0` | выключить радио (минимум потребления), `AT+CFUN=1` — включить обратно |
| `AT+CPOWD=1` | корректное выключение модуля |

**Концепты:** машина состояний вместо блокирующих `while`, восстановление по уровням, watchdog-идея «3 ошибки → жёсткий сброс».

> [!tip] Сторожевой таймер ESP32
> Добавь поверх этого аппаратный watchdog ESP32 (`esp_task_wdt`): если `loop()` завис на какой-то команде, чип перезагрузится сам. API отличается в arduino-esp32 2.x и 3.x, проверь свою версию (как с `ledcSetup` в [[ESP32 — детальный гайд основы|основах]]).

---

## Урок 13 — Капстоун: GSM-сторож для робота

Собираем всё вместе в одно устройство, которое станет **аварийным каналом** для [[GROUND Robotic Complex]]:

- 🚨 **PIR** → SMS «ALARM» + звонок владельцу (если охрана включена);
- 📩 **SMS-команды** от белого списка: `STATUS`, `ARM`, `DISARM`, `RELAY ON`, `RELAY OFF`, `STOP` (E-Stop: реле размыкает питание моторов);
- 📞 **звонок-сброс** от владельца = мгновенный `STOP` (бесплатно и быстрее SMS);
- 📤 **телеметрия** по HTTP раз в 10 минут;
- 🔁 **авто-восстановление** модуля (упрощённая версия урока 12).

`src/main.cpp` (использует всё из `gsm_at.h`: `sendSMS`, `pollSms`, `gprsOpen`, `httpRequest`, `signalDbm`, `batteryMv`, `quoted`, `simReadLine`):

```cpp
#include <Arduino.h>
#include "gsm_at.h"

#define RELAY 32      // E-Stop: реле размыкает питание моторов (LOW = включено)
#define PIR   5
#define LED   2

const char OWNER[] = "+380XXXXXXXXX";
const char APN[]   = "internet";
const char URL[]   = "http://webhook.site/твой-uuid";

bool armed = false;
bool motorsEnabled = true;
uint32_t lastAlarm = 0, lastTele = 0, lastPoll = 0, lastHealth = 0;
int failures = 0;

void setMotors(bool on) {
  motorsEnabled = on;
  digitalWrite(RELAY, on ? LOW : HIGH);
}

String statusText() {
  return "Motors: " + String(motorsEnabled ? "ON" : "STOP") +
         "\nGuard: "  + String(armed ? "ARMED" : "off") +
         "\nRSSI: "   + String(signalDbm()) + " dBm" +
         "\nVBAT: "   + String(batteryMv()) + " mV" +
         "\nUptime: " + String(millis() / 60000) + " min";
}

void onSms(const String& from, const String& raw) {
  if (from != OWNER) return;
  String cmd = raw; cmd.trim(); cmd.toUpperCase();
  Serial.println("📩 " + cmd);

  if      (cmd == "STATUS")    sendSMS(from, statusText());
  else if (cmd == "ARM")       { armed = true;  sendSMS(from, "Guard ARMED"); }
  else if (cmd == "DISARM")    { armed = false; sendSMS(from, "Guard off"); }
  else if (cmd == "STOP")      { setMotors(false); sendSMS(from, "E-STOP: motors OFF"); }
  else if (cmd == "RELAY ON")  { setMotors(true);  sendSMS(from, "Motors ON"); }
  else if (cmd == "RELAY OFF") { setMotors(false); sendSMS(from, "Motors OFF"); }
  else sendSMS(from, "Cmds: STATUS ARM DISARM STOP RELAY ON/OFF");
}

void handleUrc(const String& line) {
  if (line.startsWith("+CLIP:") && quoted(line, 0) == OWNER) {
    sendAT("ATH");                                   // сброс звонка
    setMotors(false);                                // звонок владельца = E-Stop
    Serial.println("📞 E-STOP по звонку");
  } else if (line == "RING") {
    // чужой звонок — просто ждём +CLIP
  } else if (line.indexOf("UNDER-VOLTAGE") >= 0) {
    Serial.println("⚠️ Просадка питания модема!");
  }
}

void alarm() {
  Serial.println("🚨 ALARM");
  sendSMS(OWNER, "ALARM: motion detected!");
  sendAT(String("ATD") + OWNER + ";", "OK", 5000);
  delay(20000);                                      // даём позвонить 20 с
  sendAT("ATH");
}

void sendTelemetry() {
  if (!gprsOpen(APN)) { Serial.println("❌ GPRS"); return; }
  String json = "{\"device\":\"robot-gsm\",\"rssi\":" + String(signalDbm()) +
                ",\"batteryMv\":" + String(batteryMv()) +
                ",\"motors\":" + String(motorsEnabled ? "true" : "false") +
                ",\"armed\":" + String(armed ? "true" : "false") +
                ",\"uptime\":" + String(millis() / 1000) + "}";
  String resp;
  Serial.printf("📤 telemetry → %d\n", httpRequest(1, URL, json, resp));
}

bool modemInit() {
  if (!simBegin() || !waitNetwork(90000)) return false;
  atOk("AT+CMGF=1");
  atOk("AT+CNMI=2,1,0,0,0");   // SMS храним и опрашиваем — не теряются во время HTTP
  atOk("AT+CLIP=1");
  return true;
}

void setup() {
  Serial.begin(115200);
  pinMode(RELAY, OUTPUT);
  pinMode(PIR, INPUT);
  pinMode(LED, OUTPUT);
  setMotors(true);

  while (!modemInit()) { Serial.println("❌ модем, повтор через 10 с"); delay(10000); }
  Serial.println("✅ GSM-сторож онлайн");
  sendSMS(OWNER, "Robot GSM online\n" + statusText());
}

void loop() {
  uint32_t now = millis();

  String line;
  while (simReadLine(line)) handleUrc(line);

  if (now - lastPoll > 3000)    { lastPoll = now;   pollSms(onSms); }

  if (armed && digitalRead(PIR) == HIGH && now - lastAlarm > 120000) {
    lastAlarm = now;
    alarm();
  }

  if (now - lastTele > 600000 || lastTele == 0) { lastTele = now; sendTelemetry(); }

  if (now - lastHealth > 30000) {                   // здоровье модема
    lastHealth = now;
    String r = sendAT("AT+CREG?");
    failures = (r.indexOf(",1") >= 0 || r.indexOf(",5") >= 0) ? 0 : failures + 1;
    if (failures >= 3) { Serial.println("🔁 перезапуск модема"); modemInit(); failures = 0; }
  }

  digitalWrite(LED, armed ? (now / 500) % 2 : LOW);  // мигает, когда охрана включена
}
```

**Проверка (чек-лист):**
- [ ] при старте пришла SMS «Robot GSM online» со статусом
- [ ] `STATUS` → ответ с RSSI/VBAT/аптаймом
- [ ] `ARM` → LED мигает, движение перед PIR → SMS + звонок
- [ ] звонок с твоего номера → вызов сброшен, реле разомкнулось (E-Stop)
- [ ] раз в 10 мин телеметрия на webhook.site / .NET
- [ ] вытащил антенну на 2 мин → модуль перезапустился и вернулся в сеть сам

**Концепты:** всё вместе. Надёжные SMS через хранение, URC-обработчик, два независимых канала (SMS и звонок), телеметрия, самовосстановление.

> [!note] Как это встраивается в GROUND Robotic Complex
> ESP32 уже владеет моторами, батареей и E-Stop. GSM-модуль на ней превращается в **независимый от Wi-Fi и от Raspberry Pi** аварийный канал: робот уехал из зоны Wi-Fi или Pi зависла, а ты всё равно можешь позвонить и остановить его или получить SMS с координатами (когда появится GPS из Этапа 3). Pi при этом получает статус по UART: «пришла SMS-команда X».

> [!warning] Где капстоун упрощён
> `alarm()` блокирует `loop()` на 20 с, `httpRequest()` — до минуты. Для сторожа это приемлемо: SMS не теряются, потому что хранятся на SIM. Но звонок-E-Stop в это время обработается с задержкой. Следующий шаг — вынести GSM в отдельную задачу FreeRTOS (`xTaskCreatePinnedToCore`), чтобы моторы и E-Stop не ждали модем.

---

## Шпаргалка AT-команд

| Команда | Что делает |
|---|---|
| `AT` / `ATE0` | проверка связи / выключить эхо |
| `ATI`, `AT+CGMR` | модель / прошивка |
| `AT+IPR=115200` + `AT&W` | зафиксировать скорость UART |
| `AT+CPIN?` | статус SIM (`READY`, `SIM PIN`) |
| `AT+CSQ` | сигнал: `rssi` 0–31 → dBm = −113 + 2·rssi |
| `AT+CREG?` | регистрация: 1 дом, 5 роуминг, 2 поиск, 3 отказ |
| `AT+COPS?` | оператор |
| `AT+CBC` | заряд %, напряжение мВ |
| `AT+CCLK?` | время (после `AT+CLTS=1`, `AT&W`, перезапуск) |
| `AT+CMGF=1` | SMS в текстовом режиме |
| `AT+CMGS="номер"` → текст → Ctrl+Z | отправить SMS |
| `AT+CNMI=2,2,0,0,0` / `2,1,0,0,0` | SMS сразу в UART / хранить + `+CMTI` |
| `AT+CMGL="REC UNREAD"` | непрочитанные SMS |
| `AT+CMGD=1,4` | удалить все SMS |
| `AT+CSCA?` | номер SMS-центра (если SMS не уходят) |
| `AT+CLIP=1` | показывать номер звонящего |
| `ATD+380…;` / `ATA` / `ATH` | позвонить / ответить / положить трубку |
| `AT+SAPBR=…` | GPRS-носитель (урок 9) |
| `AT+HTTPINIT` … `AT+HTTPTERM` | HTTP-клиент (урок 9) |
| `AT+CSCLK=2` / `AT+CFUN=0` | авто-сон / выключить радио |
| `AT+CFUN=1,1` | программная перезагрузка |

---

## Диагностика проблем

| Симптом | Причина → решение |
|---|---|
| LED не горит | нет питания, перепутана полярность |
| LED мигает и гаснет, в UART повторяется `RDY` / `UNDER-VOLTAGE` | **питание** (раздел 1.2): ток, толще провода, конденсатор ближе к модулю |
| ESP32 перезагружается, когда модем передаёт | модем и ESP32 питаются от одного слабого источника → раздели питание, общей оставь только землю |
| На `AT` нет ответа | RX/TX перепутаны; нет общей земли; не та скорость → несколько `AT` подряд |
| Мусор вместо ответа | несовпадение скорости → `AT+IPR=115200`, `AT&W` |
| `+CPIN: SIM PIN` | отключи PIN в телефоне (или `AT+CPIN=1234`) |
| `+CME ERROR: 10` | SIM не вставлена или вставлена криво |
| `+CREG: 0,2` бесконечно | нет антенны, нет 2G в точке, слабое питание |
| `+CREG: 0,3` | отказ сети: SIM не активирована, заблокирована, нет услуг |
| SMS: `+CMS ERROR` | баланс; номер SMS-центра (`AT+CSCA?`); формат номера `+380…` |
| `+HTTPACTION: 0,601` | GPRS не открыт или неверный APN; интернет не подключён на тарифе |
| `+HTTPACTION: 0,603` | DNS не резолвит — проверь адрес или попробуй IP |
| HTTPS не работает | ожидаемо для SIM800L → HTTP или 4G-модуль |

---

## Приложение A. Тот же модуль на Raspberry Pi

Если модем нужен именно на Pi (например, дать Pi 2 интернет через PPP, у неё ведь нет Wi-Fi).

**Подключение:** питание модуля как в разделе 1.2 (**не от Pi!**), общая земля.

| SIM800L | Raspberry Pi |
|---|---|
| TXD | физ. пин 10 (GPIO 15, RXD) |
| RXD | физ. пин 8 (GPIO 14, TXD) через делитель 1 кОм / 2 кОм |
| GND | физ. пин 6 (GND) + минус источника |

UART должен быть включён, а консоль на нём выключена. Это уже сделано в [[Raspberry Pi — детальный гайд основы#0.4 Базовая настройка на Pi|0.4 основ]] (`raspi-config` → Serial Port → login shell: **No**, serial hardware: **Yes**). Порт — `/dev/serial0`.

**Ручной режим (аналог урока 2):**
```bash
sudo apt install -y minicom
minicom -D /dev/serial0 -b 115200     # выход: Ctrl+A, затем X
```

**Python (аналог урока 3–4):**
```python
# ~/lessons/sim800l.py
import serial, time

sim = serial.Serial("/dev/serial0", 115200, timeout=1)

def at(cmd: str, wait: float = 1.0) -> str:
    sim.reset_input_buffer()
    sim.write((cmd + "\r\n").encode())
    time.sleep(wait)
    return sim.read(sim.in_waiting or 1).decode(errors="ignore").strip()

def send_sms(number: str, text: str) -> bool:
    at("AT+CMGF=1")
    at(f'AT+CMGS="{number}"', 0.5)          # ждём '>'
    sim.write(text.encode() + b"\x1a")      # текст + Ctrl+Z
    time.sleep(5)
    return "+CMGS" in sim.read(sim.in_waiting or 1).decode(errors="ignore")

for _ in range(5):                           # синхронизация автобода
    if "OK" in at("AT", 0.3):
        break
print(at("ATE0"))
print(at("AT+CSQ"))
print(at("AT+CREG?"))
print("SMS:", send_sms("+380XXXXXXXXX", "Hello from Raspberry Pi"))
```

**Интернет для Pi через PPP** (для любопытства): пакет `ppp`, скрипт `chat` с APN `internet`, поднимается интерфейс `ppp0`. Скорость dial-up'а, зато Pi 2 выходит в сеть без Wi-Fi и кабеля.

---

## Куда дальше

> [!info] Статус по репо esp32-lessons (2026-12-18)
> Сверено с [esp32-lessons](https://github.com/koliesnikyevhenii/esp32-lessons) (`src/gsm-sim800l-lessons/`, `include/gsm_at.h`, коммит `f17884b` от 2026-10-15):
> - [ ] Урок 1 — питание и NETLIGHT (без кода; подразумевается уроками ниже — модем отвечает и регистрируется в сети)
> - [ ] Урок 2 — AT-команды руками — `lesson_uart_gsm_manual_command.cpp` (автобод, `monitor_echo`, SIM на RX 27 / TX 26)
> - [ ] Урок 3 — общий `gsm_at.h` — `include/gsm_at.h` (`atOk`, `atHasOk`/`atHasError`, `simBegin`, `waitNetwork`, `signalDbm`, `batteryMv`)
> - [ ] Урок 4 — SMS по кнопке — *частично*: отправка SMS есть (`sendSMS` в `gsm_at.h`, триггер «777» в мониторе), кнопки на GPIO 4 нет
> - [ ] Урок 5 — приём SMS — `lesson_smsretrive_viauartwithoutsave.cpp` (`AT+CNMI=2,2,0,0,0`)
> - [ ] Урок 6 — реле по SMS + белый список — `lesson_relay_sms.cpp` (`RELAY ON/OFF`, `STATUS`)
> - [ ] Уроки 7–13 (UCS2, звонки, GPRS/HTTP, POST в .NET, TinyGSM + MQTT, машина состояний, капстоун) — скетчей нет
>
> Итого ≈ 5 из 13 уроков (Блоки A–B без кириллицы).

- [ ] Пройти уроки 1–13 и отметить здесь галочками
- [ ] Вынести GSM в отдельную задачу FreeRTOS (фон), чтобы моторы не ждали модем
- [ ] + GPS-модуль (NEO-6M) → SMS «где робот» со ссылкой на Google Maps
- [ ] Связать с RabbitMQ из [[ESP32 - продвинутый гайд#Этап 2. IoT Foundation (1 неделя)|Этапа 2]] через публичный брокер или VPS
- [ ] Когда упрёшься в 2G/HTTPS — переход на **SIM7600 / A7670** (4G LTE, нормальный TLS, TinyGSM поддерживает, код почти не меняется)


---

## SMSC — центр SMS оператора

**SMSC (Short Message Service Center)** — это **центр обработки SMS у мобильного оператора**. По сути, сервер-посредник, через который проходят обычные SMS.

Когда твой SIM800L отправляет сообщение, схема примерно такая:

**SIM800L → базовая станция → сеть оператора → SMSC → сеть получателя → телефон получателя**

SMSC выполняет несколько важных задач: принимает SMS, определяет куда его доставить, временно хранит сообщение, если телефон получателя недоступен, повторяет попытки доставки и формирует отчёт о доставке, если он запрошен.

У SIM800L можно посмотреть адрес SMSC, записанный для SIM:

```
AT+CSCA?
// +CSCA: "+380XXXXXXXXX",145   ← номер SMS-центра оператора
```

Если SMS не уходят (`+CMS ERROR`), а сеть и баланс в порядке — проверь, что SMSC задан; при необходимости записать вручную: `AT+CSCA="+380…"` (номер SMS-центра берётся у оператора).

---

## Справочник AT-команд (расширенный)

> Перенесено из отдельной заметки `AT commands` (объединено сюда). Короткая версия — в [[#Шпаргалка AT-команд]]. Здесь — полный список с комментариями, удобно копировать в монитор порта.

```
AT              // проверка связи с модемом
AT+CPIN?        // видит ли SIM и нужен ли PIN
AT+CSQ          // уровень сигнала
AT+CREG?        // зарегистрирован ли в GSM-сети
AT+COPS?        // к какому оператору подключён

ATD+380XXXXXXXXX;   // позвонить
ATH                  // завершить звонок

AT+CMGF=1            // SMS в текстовом режиме
AT+CMGS="+380..."    // отправить SMS

```


```
// === ИНФОРМАЦИЯ О МОДЕМЕ ===

ATI
// Информация о модеме/прошивке

AT+GMR
// Версия firmware

AT+GSN
// IMEI модема

AT+CIMI
// IMSI SIM-карты

AT+CCID
// ICCID — серийный номер SIM


// === SIM ===

AT+CPIN?
// Статус SIM: READY / PIN / ошибка

AT+CPBS?
// Какая телефонная книга выбрана

AT+CPBR=1,10
// Прочитать первые записи телефонной книги своей SIM


// === СОТОВАЯ СЕТЬ ===

AT+CSQ
// Уровень сигнала

AT+CREG?
// GSM-регистрация

AT+CREG=2
// Включить расширенную информацию о регистрации

AT+COPS?
// Текущий оператор

AT+COPS=?
// Поиск доступных операторов
// Может выполняться довольно долго

AT+COPS=0
// Вернуться к автоматическому выбору оператора


// === СОСТОЯНИЕ РАДИОМОДУЛЯ ===

AT+CFUN?
// Текущий режим работы

AT+CFUN=0
// Выключить радиочасть

AT+CFUN=1
// Полная функциональность


// === МОНИТОРИНГ ПИТАНИЯ ===

AT+CBC
// Напряжение аккумулятора/питания и уровень заряда
// Очень интересно именно для нашей проблемы с просадками


// === ЗВОНКИ ===

ATD+380XXXXXXXXX;
// Позвонить

ATH
// Положить трубку

ATA
// Ответить на входящий вызов

AT+CLCC
// Показать состояние текущих звонков

AT+CLIP=1
// Показывать номер входящего абонента


// === SMS ===

AT+CMGF=1
// Текстовый режим SMS

AT+CMGL="ALL"
// Показать SMS

AT+CMGR=1
// Прочитать SMS №1

AT+CNMI=2,1,0,0,0
// Получать уведомление о новой SMS


// === GPRS / ИНТЕРНЕТ ===

AT+CGATT?
// Подключён ли пакетный сервис

AT+CGATT=1
// Attach к GPRS

AT+CSTT="APN"
// Настройка APN

AT+CIICR
// Поднять GPRS-соединение

AT+CIFSR
// Получить IP-адрес

AT+CIPSTATUS
// Состояние TCP/IP

AT+CIPSTART="TCP","example.com","80"
// Открыть TCP-соединение с сервером
```

> [!note] Два способа поднять GPRS
> Команды `AT+CSTT` → `AT+CIICR` → `AT+CIFSR` → `AT+CIPSTART` — это **TCP/IP-стек** модема (сырой TCP/UDP-сокет). Для HTTP в уроке 9 используется другой путь — **bearer** `AT+SAPBR` + `AT+HTTPINIT`/`AT+HTTPACTION`. Не смешивай их в одной сессии: закрывай одно (`AT+CIPSHUT` / `AT+SAPBR=0,1`) перед другим.

> [!tip] `AT+CBC` и просадки питания
> `AT+CBC` возвращает `+CBC: <заряжается>,<процент>,<мВ>`. Если во время передачи напряжение падает ниже ~3.5 В, модем перезагружается (`UNDER-VOLTAGE`) — см. раздел про питание и [[#Диагностика проблем]].
