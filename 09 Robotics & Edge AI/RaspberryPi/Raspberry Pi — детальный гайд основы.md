# Этап 1 — Hello Raspberry Pi: детальный гайд

> Пошаговый разбор всех 21 урока базового уровня. Продолжение — проект полётного контроллера в [[Raspberry Pi - продвинутый гайд (полётный контроллер)]].
> Плата: **Raspberry Pi 2 Model B** (см. [[Raspberry Pi 2 Model B]]). Язык: **Python 3** (+ немного Bash). Работаем **headless** — без монитора, по SSH.

> [!important] Главное отличие от ESP32
> ESP32 — микроконтроллер: одна программа, которая «и есть» вся система. Raspberry Pi — **полноценный компьютер с Linux**. Твой скрипт — просто один процесс из сотни, рядом крутятся SSH, сеть, логи, планировщик. Отсюда три следствия, которые проходят через весь курс:
> 1. **Нет АЦП.** `analogRead` нет вообще — аналоговые датчики читаем через Arduino по USB (Урок 11).
> 2. **Логика строго 3.3 В, и защиты нет.** 5 В на GPIO = мёртвый пин, а иногда и мёртвая плата. Прощать, как ESP32, не будет.
> 3. **Не реальное время.** `sleep(0.001)` может проспать и 3 мс — Linux решает, когда тебя будить. Для лампочек это неважно, а для полётного контроллера это главная проблема (её разбираем на продвинутом уровне).

---

## 0. Подготовка (делается один раз)

### 0.1 Что понадобится

| Вещь | Зачем |
|---|---|
| microSD **8–32 ГБ** (Class 10 / A1) | на ней живёт ОС |
| Блок питания **micro-USB 5 В / 2–2.5 А** | от слабой зарядки телефона Pi тихо сбоит (см. Урок 1) |
| **Ethernet-кабель** до роутера | у Pi 2 **нет Wi-Fi**. Альтернатива — USB Wi-Fi свисток |
| Перемычки **мама-папа** | от гребёнки Pi до макетки |
| Макетная плата MB-102, резисторы, датчики | из наборов ESP32/Arduino/22-в-1 |
| Arduino Uno + USB-кабель | будет «АЦП» для Pi (Урок 11) |

### 0.2 Запись ОС (headless)

1. Скачай **Raspberry Pi Imager** на Windows.
2. Device: **Raspberry Pi 2**. OS: **Raspberry Pi OS Lite (32-bit)** — без рабочего стола, 1 ГБ RAM нам нужны для своего кода.
3. Перед записью нажми **Edit settings / OS customisation**:
   - hostname: `skypi` (так будет называться весь проект)
   - username / password: например `pi` / свой пароль
   - вкладка **Services → Enable SSH** (по паролю или сразу по ключу, если есть `~/.ssh/id_ed25519.pub`)
   - locale / timezone: `Asia/Jerusalem` или свой
4. Запиши карту, вставь в Pi, подключи Ethernet, **потом** питание.

### 0.3 Первое подключение

```powershell
# на Windows (PowerShell) — через ~1–2 минуты после включения
ping skypi.local
ssh pi@skypi.local
```

> Если `skypi.local` не находится — посмотри IP в админке роутера (список DHCP-клиентов) и заходи `ssh pi@192.168.x.x`.

### 0.4 Базовая настройка на Pi

```bash
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y git i2c-tools python3-venv python3-pip python3-gpiozero pigpio python3-pigpio

# включаем I2C, выключаем консоль на UART (пины 14/15 нужны нам как GPIO)
sudo raspi-config
#   Interface Options → I2C → Yes
#   Interface Options → Serial Port → login shell: No → serial hardware: No
sudo reboot
```

Демон `pigpio` даёт точные тайминги (DMA) — нужен для ультразвука и позже для сервоприводов:

```bash
sudo systemctl enable --now pigpiod
```

> [!warning] Если `apt` не находит `pigpio`
> В новых версиях Raspberry Pi OS пакета может не быть. Тогда собери из исходников (на Pi 2 займёт ~10 минут):
> `git clone https://github.com/joan2937/pigpio && cd pigpio && make && sudo make install`, после этого `sudo pigpiod` запускает демон.

### 0.5 Python-окружение (venv)

Современный Raspberry Pi OS **запрещает** `pip install` в системный Python (PEP 668, ошибка `externally-managed-environment`). Поэтому делаем venv, но **с доступом к системным пакетам**, чтобы видеть `gpiozero`/`pigpio` из apt:

```bash
python3 -m venv --system-site-packages ~/venv
echo 'source ~/venv/bin/activate' >> ~/.bashrc
source ~/venv/bin/activate

pip install smbus2 pyserial RPLCD bmp280 adafruit-circuitpython-dht flask
mkdir -p ~/lessons && cd ~/lessons
```

Аналогия из .NET: venv — это как локальная папка `packages` + `global.json` для проекта: зависимости изолированы и не ломают систему.

### 0.6 Где писать код

| Способ | Плюсы / минусы |
|---|---|
| **VS Code → Remote-SSH** → `pi@skypi.local` | как локально, но сервер VS Code на Pi 2 съедает ~300 МБ RAM и долго стартует |
| Редактировать на Windows + `scp урок.py pi@skypi.local:~/lessons/` | лёгкий Pi, но руками копировать |
| `nano урок.py` прямо в SSH | для мелких правок — идеально |

Рекомендую Remote-SSH для уроков, `nano` для быстрых правок конфигов.

---

## 1. Единая карта пинов (собери один раз — используй везде)

> [!danger] Два правила, которые нельзя нарушать
> - На любой GPIO — **максимум 3.3 В**. Любой сигнал от 5-вольтового датчика — только через делитель.
> - Нумерация: в коде везде **BCM** (`GPIO17`), а на гребёнке считаем **физические пины** (1–40). Это разные числа! Команда `pinout` на Pi рисует шпаргалку прямо в терминале.

```
            3V3  (1) (2)  5V
  SDA  GPIO 2    (3) (4)  5V
  SCL  GPIO 3    (5) (6)  GND
       GPIO 4    (7) (8)  GPIO 14  TXD
            GND  (9) (10) GPIO 15  RXD
       GPIO 17  (11) (12) GPIO 18  PWM0
       GPIO 27  (13) (14) GND
       GPIO 22  (15) (16) GPIO 23
            3V3 (17) (18) GPIO 24
  MOSI GPIO 10  (19) (20) GND
  MISO GPIO 9   (21) (22) GPIO 25
  SCLK GPIO 11  (23) (24) GPIO 8   CE0
            GND (25) (26) GPIO 7   CE1
  ID_SD GPIO 0  (27) (28) GPIO 1   ID_SC   ← не трогать (EEPROM HAT)
       GPIO 5   (29) (30) GND
       GPIO 6   (31) (32) GPIO 12  PWM0
  PWM1 GPIO 13  (33) (34) GND
  PWM1 GPIO 19  (35) (36) GPIO 16
       GPIO 26  (37) (38) GPIO 20
            GND (39) (40) GPIO 21
```

Пин 1 — тот, у которого **квадратная** площадка пайки снизу платы, ближе к углу со слотом microSD.

| Компонент | GPIO (BCM) | Физ. пин | Питание / примечание |
|---|---|---|---|
| LED красный | 17 | 11 | + 220 Ом |
| LED жёлтый | 27 | 13 | + 220 Ом |
| LED зелёный | 22 | 15 | + 220 Ом |
| RGB: R / G / B | 5 / 6 / 26 | 29 / 31 / 37 | каждый канал + 220 Ом |
| Buzzer активный | 23 | 16 | через 220 Ом (или NPN-транзистор) |
| Buzzer пассивный | 24 | 18 | через 220 Ом |
| Кнопка | 16 | 36 | внутренний pull-up, второй контакт на GND |
| PIR HC-SR501 | 4 | 7 | VCC → **5V** (пин 2), выход у него 3.3 В — безопасно |
| ИК YL-63 (OUT) | 25 | 22 | VCC → **3.3V**! (от 5V он отдаст 5 В в пин) |
| Сенсор касания TTP223 | 21 | 40 | VCC → 3.3V |
| DHT11 (DATA) | 13 | 33 | VCC → 3.3V |
| HC-SR04 TRIG / ECHO | 14 / 15 | 8 / 10 | VCC → 5V, **ECHO только через делитель 1к/2к** |
| I2C SDA / SCL (BMP280, MPU6050) | 2 / 3 | 3 / 5 | VCC → 3.3V, общая шина |
| LCD 1602: RS / E / D4 / D5 / D6 / D7 | 7 / 8 / 9 / 10 / 11 / 12 | 26 / 24 / 21 / 19 / 23 / 32 | VDD → 5V, **RW → GND** |
| Реле IN1 / IN2 | 18 / 19 | 12 / 35 | см. Урок 18 про питание |
| Arduino Uno (АЦП: потенциометр, фоторезистор) | USB | — | `/dev/ttyUSB0` или `/dev/ttyACM0` |

> Пины 7–11 — это шина SPI, а 14/15 — UART. Мы их отключили (SPI выключен по умолчанию, UART — в п. 0.4), поэтому они работают как обычные GPIO. Если когда-нибудь понадобится SPI-модуль (например, RFID RC522 или АЦП MCP3008) — LCD придётся пересадить.

### Концепции, которые стоят за картой

**Ток GPIO.** У ESP32 пин держит до ~40 мА, у Pi — **~16 мА на пин и ~50 мА на все пины вместе**. Поэтому светодиоды только через 220 Ом (≈6 мА каждый), а зуммер лучше через транзистор. Всё, что потребляет больше (реле, моторы, сервы), — **никогда** не питается от GPIO, только управляется.

**3.3V и 5V на гребёнке.** Пины 2/4 (5V) идут почти напрямую от блока питания — оттуда можно питать датчики. Пины 1/17 (3.3V) — от стабилизатора на плате, бюджет скромный, на датчики хватит.

**Делитель для 5-вольтовых сигналов.** HC-SR04 отвечает на ECHO импульсом **5 В**. Делаем делитель: `ECHO → 1 кОм → [точка] → 2 кОм → GND`, а в точку подключаем GPIO 15. Напряжение: 5 × 2/(1+2) = **3.33 В**. 2 кОм = два резистора по 1 кОм последовательно.

```
HC-SR04 ECHO ──[1 кОм]──┬── GPIO 15
                        │
                     [1 кОм]
                        │
                     [1 кОм]
                        │
                       GND
```

**Общая земля** — как и в ESP32: GND Pi, GND макетки и GND любого внешнего питания соединены в одну шину. Минусовая полоска макетки = пин 6 Pi.

**Pull-up на кнопке.** Точно как `INPUT_PULLUP` у ESP32: в gpiozero `Button(16)` по умолчанию включает внутреннюю подтяжку к 3.3 В, нажатие замыкает на GND → логика инвертирована, но библиотека прячет это за `is_pressed`.

**Макетка.** Правила те же, что в [[ESP32 — детальный гайд основы]]: боковые шины `+/−` — питание вдоль, столбцы `A–E` и `F–J` — отдельные узлы, канавка посередине разрывает связь. Pi на макетку не ставится — тянем мама-папа перемычки от гребёнки. Удобно купить **T-Cobbler** (переходник 40-пин шлейфом на макетку) — сильно меньше шансов ошибиться пином.

> [!tip] Сделай две шины питания
> Верхнюю `+` шину подключи к **3.3V** (пин 1), нижнюю `+` — к **5V** (пин 2), обе `−` — к **GND** (пины 6 и 9). И подпиши маркером. Самая дорогая ошибка на Pi — ткнуть датчик не в ту шину.

---

# Блок A. Linux прежде Python

## Урок 1 — Знакомство с платой: здоровье, температура, питание

**Схема:** ничего не подключаем.

```bash
uname -a                       # ядро и архитектура (armv7l — 32-битный ARM)
cat /proc/cpuinfo | grep -E "model name|Hardware|Revision"
free -h                        # сколько из 1 ГБ RAM свободно
df -h /                        # место на SD
vcgencmd measure_temp          # температура SoC
vcgencmd get_throttled         # проблемы с питанием
htop                           # 4 ядра и процессы (q — выход)
pinout                         # шпаргалка пинов прямо в терминале
```

**Как читать `get_throttled`:**

| Значение | Смысл |
|---|---|
| `throttled=0x0` | всё хорошо |
| бит 0 (`0x1`) | **сейчас** напряжение просело |
| бит 16 (`0x10000`) | просадка **была** с момента загрузки |
| бит 2 / 18 | тротлинг частоты |

Если видишь `0x50005` или `0x50000` — блок питания или кабель не тянут. Меняй на нормальный 2.5 А и короткий толстый кабель. Половина «мистических» глюков Pi — отсюда.

**Проверка:** температура в покое 40–55 °C, `throttled=0x0`.
**Концепты:** Linux-команды, `vcgencmd`, питание как источник багов.

---

## Урок 2 — LED без Python: управляем пином из shell

**Схема:** красный LED: длинная нога → 220 Ом → **GPIO 17 (пин 11)**, короткая → GND.

```bash
pinctrl get 17            # текущий режим пина
pinctrl set 17 op dh      # op = output, dh = drive high  → LED горит
pinctrl set 17 dl         # drive low                     → LED гаснет

# мигаем 10 раз в Bash
for i in $(seq 10); do pinctrl set 17 op dh; sleep 0.3; pinctrl set 17 dl; sleep 0.3; done
```

> `pinctrl` — утилита Raspberry Pi OS для прямого доступа к пинам. Для отладки это лучший друг: «работает ли вообще пин и светодиод?» проверяется за секунду, без кода.

**Проверка:** LED мигает 10 раз.
**Концепты:** GPIO в Linux — просто ресурс ОС; сначала проверяем железо, потом пишем код.

---

# Блок B. Цифровой выход (gpiozero)

## Урок 3 — Blink на Python

**Схема:** та же, LED на GPIO 17.

```python
# ~/lessons/l03_blink.py
from gpiozero import LED
from signal import pause

led = LED(17)
led.blink(on_time=0.5, off_time=0.5)   # мигание в фоновом потоке
pause()                                # держим программу живой (Ctrl+C — выход)
```

```bash
python l03_blink.py
```

Сравни с ESP32: там `loop()` с `delay()`. Здесь `blink()` запускает **фоновый поток**, а главный поток свободен. Для Linux это естественно: у тебя 4 ядра и потоки из коробки.

Вариант «как на ESP32», чтобы почувствовать разницу:

```python
from gpiozero import LED
from time import sleep

led = LED(17)
while True:
    led.on();  sleep(0.5)
    led.off(); sleep(0.5)
```

**Проверка:** LED мигает раз в секунду. `Ctrl+C` — gpiozero сам вернёт пин в безопасное состояние.
**Концепты:** `gpiozero`, фоновые потоки, нумерация BCM.

---

## Урок 4 — Светофор (+ неблокирующий вариант)

**Схема:** красный GPIO 17, жёлтый GPIO 27, зелёный GPIO 22 — каждый через 220 Ом.

```python
# ~/lessons/l04_traffic.py
from gpiozero import TrafficLights
from time import sleep

lights = TrafficLights(red=17, amber=27, green=22)

while True:
    lights.red.on();   sleep(3); lights.red.off()
    lights.green.on(); sleep(3); lights.green.off()
    lights.amber.on(); sleep(1); lights.amber.off()
```

**Челлендж — без `sleep` в главном цикле** (тот же паттерн `millis()`, что на ESP32, только через `time.monotonic()`):

```python
from gpiozero import TrafficLights
import time

lights = TrafficLights(17, 27, 22)
PHASES = [("red", 3.0), ("green", 3.0), ("amber", 1.0)]
phase, t0 = 0, time.monotonic()
lights.red.on()

while True:
    name, duration = PHASES[phase]
    if time.monotonic() - t0 >= duration:
        getattr(lights, name).off()
        phase = (phase + 1) % len(PHASES)
        getattr(lights, PHASES[phase][0]).on()
        t0 = time.monotonic()
    # здесь можно опрашивать кнопки/датчики — цикл не заблокирован
    time.sleep(0.01)
```

> `time.monotonic()` — не `time.time()`! Системное время на Pi может прыгнуть (у Pi 2 нет часов реального времени, время приходит по NTP после загрузки сети). `monotonic` никогда не идёт назад — для интервалов только он.

**Проверка:** красный → зелёный → жёлтый по кругу.
**Концепты:** композитные устройства gpiozero, неблокирующий цикл, `monotonic` vs `time`.

---

## Урок 5 — RGB-светодиод (программный PWM)

**Схема:** общий вывод → GND (общий катод) или 3.3V (общий анод). R/G/B → 220 Ом → GPIO 5 / 6 / 26.

```python
# ~/lessons/l05_rgb.py
from gpiozero import RGBLED
from time import sleep

rgb = RGBLED(red=5, green=6, blue=26, active_high=True)  # общий анод → active_high=False

colors = {
    "красный": (1, 0, 0), "зелёный": (0, 1, 0), "синий": (0, 0, 1),
    "жёлтый": (1, 1, 0), "голубой": (0, 1, 1), "фиолетовый": (1, 0, 1),
    "тёплый белый": (1, 0.6, 0.2),
}

for name, c in colors.items():
    print(name)
    rgb.color = c
    sleep(0.8)

rgb.pulse(fade_in_time=1, fade_out_time=1, on_color=(0, 0, 1))  # «дыхание» синим
sleep(6)
```

> **Аппаратный vs программный PWM.** У ESP32 16 аппаратных каналов `ledc`. У Pi аппаратных PWM **всего 2 канала** (GPIO 12/18 и 13/19). Всё остальное gpiozero делает программно — поток дёргает пин по таймеру. Для LED это незаметно, но если посмотреть на свечение через камеру телефона, иногда видно мерцание. Для сервоприводов программный PWM не годится — там нужен pigpio (продвинутый уровень).

**Проверка:** цвета по очереди, потом плавное «дыхание».
**Концепты:** PWM, значения 0.0–1.0 вместо 0–255, аппаратный vs программный ШИМ.

---

# Блок B2. Звук

## Урок 6 — Активный buzzer

**Схема:** «+» → 220 Ом → GPIO 23, «−» → GND.
Лучше (громче и безопаснее для пина): GPIO 23 → 1 кОм → база NPN-транзистора (S8050/2N2222), эмиттер → GND, коллектор → «−» зуммера, «+» зуммера → 5V.

```python
# ~/lessons/l06_buzzer.py
from gpiozero import Buzzer
from time import sleep

bz = Buzzer(23)

def beep(times, on=0.1, off=0.1):
    for _ in range(times):
        bz.on(); sleep(on); bz.off(); sleep(off)

beep(1)            # «готов»
sleep(1)
beep(3, 0.05, 0.05)  # «ошибка»
sleep(1)
bz.beep(on_time=0.2, off_time=0.8, n=5, background=False)  # встроенный вариант
```

**Проверка:** писки по шаблонам. Запомни идею **звуковых кодов** — у настоящих полётных контроллеров бипер это главный интерфейс («армлен», «нет GPS», «батарея садится»). Мы это используем в продвинутой части.

---

## Урок 7 — Пассивный buzzer (мелодия)

**Схема:** GPIO 24 → 220 Ом → «+», «−» → GND.

```python
# ~/lessons/l07_melody.py
from gpiozero import TonalBuzzer
from gpiozero.tones import Tone
from time import sleep

bz = TonalBuzzer(24)   # диапазон по умолчанию: A3..A5

scale = ["C4", "D4", "E4", "F4", "G4", "A4", "B4", "C5"]
for note in scale:
    bz.play(Tone(note))
    sleep(0.3)
bz.stop()
```

> Если звук «хрипит» — это программный PWM + планировщик Linux. Запусти с pigpio (точные тайминги через DMA):
> `GPIOZERO_PIN_FACTORY=pigpio python l07_melody.py` — звук станет чище.

**Проверка:** гамма до–до. Сравни с активным: там только «есть/нет», тут частоту задаёшь ты.
**Концепты:** частота = высота тона, pin factory в gpiozero.

---

# Блок C. Цифровой вход

## Урок 8 — Кнопка: опрос vs события

**Схема:** один контакт кнопки → GPIO 16, второй → GND (кнопка **поперёк канавки**, как в ESP32-гайде).

**Вариант 1 — опрос (как `loop()` на ESP32):**

```python
from gpiozero import Button
from time import sleep

btn = Button(16, bounce_time=0.05)   # pull-up включён по умолчанию, антидребезг 50 мс
while True:
    print("нажата" if btn.is_pressed else "отпущена")
    sleep(0.2)
```

**Вариант 2 — события (как делается на Linux):**

```python
# ~/lessons/l08_button.py
from gpiozero import Button
from signal import pause

btn = Button(16, bounce_time=0.05)
count = 0

def on_press():
    global count
    count += 1
    print(f"Кнопка нажата ({count})")

btn.when_pressed = on_press
btn.when_released = lambda: print("   отпущена")
pause()
```

Это ровно `event += handler` из C#. Колбэк вызывается **из фонового потока** gpiozero — запомни, когда дойдёшь до общих переменных между потоками.

**Проверка:** одно нажатие = одна строка «Кнопка нажата».
**Концепты:** polling vs event-driven, `bounce_time`, колбэки в другом потоке.

---

## Урок 9 — Toggle и долгое нажатие

**Схема:** кнопка GPIO 16 + красный LED GPIO 17 + зелёный GPIO 22.

```python
# ~/lessons/l09_toggle.py
from gpiozero import Button, LED
from signal import pause

btn = Button(16, bounce_time=0.05, hold_time=2)
red, green = LED(17), LED(22)
held = False

def released():
    global held
    if held:          # отпустили после долгого удержания — это не «клик»
        held = False
        return
    red.toggle()

def long_press():
    global held
    held = True
    green.blink(0.1, 0.1, n=10)
    print("Долгое нажатие: режим «сброс»")

btn.when_released = released
btn.when_held = long_press
pause()
```

**Проверка:** короткий клик переключает красный; удержание 2 с — зелёный быстро мигает, красный не переключается.
**Зачем:** в продвинутой части так будет работать **ARM**-кнопка: случайный клик не должен «армить» контроллер, только осознанное удержание.

---

## Урок 10 — Охранная система: PIR + ИК + касание

**Схема:**
- PIR HC-SR501: VCC → 5V, OUT → GPIO 4, GND.
- ИК YL-63: VCC → **3.3V**, OUT → GPIO 25, GND.
- TTP223: VCC → 3.3V, I/O → GPIO 21, GND.
- Реакция: красный LED 17 + активный buzzer 23.

```python
# ~/lessons/l10_guard.py
from gpiozero import MotionSensor, DigitalInputDevice, LED, Buzzer
from signal import pause
from datetime import datetime

pir = MotionSensor(4)
ir = DigitalInputDevice(25, pull_up=None, active_state=False)  # LOW = препятствие
touch = DigitalInputDevice(21, pull_up=None, active_state=True)
alarm_led, bz = LED(17), Buzzer(23)
armed = True

def log(msg):
    print(f"{datetime.now():%H:%M:%S}  {msg}")

def intruder(source):
    if armed:
        log(f"ТРЕВОГА: {source}")
        alarm_led.blink(0.1, 0.1, n=10)
        bz.beep(0.05, 0.05, n=6)

def toggle_arm():
    global armed
    armed = not armed
    log("Охрана ВКЛ" if armed else "Охрана ВЫКЛ")

pir.when_motion = lambda: intruder("движение (PIR)")
ir.when_activated = lambda: intruder("препятствие (ИК)")
touch.when_activated = toggle_arm

log("Прогрев PIR 30–60 с, может ложно срабатывать...")
pause()
```

> Нюансы датчиков — те же, что в ESP32-гайде: PIR прогревается до минуты, у него два потенциометра (чувствительность и время удержания); у YL-63 дальность крутится подстроечником.

**Проверка:** махнул рукой — тревога; поднёс ладонь к ИК — тревога; коснулся сенсора — охрана выключилась, тревог нет.
**Концепты:** несколько источников событий, общее состояние (`armed`), логирование со временем.

---

# Блок D. Аналоговый вход — у Pi его нет

## Урок 11 — Arduino как АЦП по USB-serial

У Raspberry Pi **нет ни одного аналогового входа**. Три пути:

| Способ | Плюсы | Минусы |
|---|---|---|
| **Arduino по USB** (этот урок) | всё уже есть, 6 каналов по 10 бит, не занимает GPIO | нужен второй скетч |
| АЦП **ADS1115** (I2C, 16 бит) | 4 канала на той же I2C-шине, точный | нужно докупить (~3$) |
| АЦП **MCP3008** (SPI, 10 бит) | 8 каналов, быстрый | занимает SPI (= наши пины LCD) |

Выбираем Arduino — это ещё и знакомство с архитектурой **«компьютер + микроконтроллер»**, на которой построены настоящие дроны (companion computer + flight controller).

**Схема на Arduino Uno:**
- Потенциометр: крайние → 5V и GND, средний → **A0**.
- Модуль фоторезистора: VCC → 5V, GND, AO → **A1**.
- Arduino → USB → Pi (питание тоже по USB).

**Скетч для Arduino** (заливаешь с Windows, как раньше):

```cpp
// arduino_adc.ino — шлёт показания раз в 50 мс
void setup() {
  Serial.begin(115200);
}

void loop() {
  int pot = analogRead(A0);   // 0..1023
  int ldr = analogRead(A1);
  Serial.print("ADC,");
  Serial.print(pot);
  Serial.print(",");
  Serial.println(ldr);
  delay(50);
}
```

**На Pi:**

```bash
ls /dev/serial/by-id/          # стабильное имя порта
ls /dev/ttyUSB* /dev/ttyACM*   # клон на CH340 → ttyUSB0, оригинал → ttyACM0
```

```python
# ~/lessons/l11_adc.py
import serial
from gpiozero import PWMLED

PORT = "/dev/ttyUSB0"          # или /dev/ttyACM0
led = PWMLED(17)

with serial.Serial(PORT, 115200, timeout=1) as ser:
    ser.reset_input_buffer()
    while True:
        line = ser.readline().decode(errors="ignore").strip()
        if not line.startswith("ADC,"):
            continue                       # мусор/обрывок строки при старте
        try:
            _, pot, ldr = line.split(",")
            pot, ldr = int(pot), int(ldr)
        except ValueError:
            continue
        led.value = pot / 1023             # потенциометр → яркость
        print(f"pot={pot:4d}  light={ldr:4d}")
```

> **Подвох:** когда Pi открывает порт, Arduino **перезагружается** (линия DTR дёргает reset). Первые ~2 секунды данных нет, потом может прийти обрывок строки. Поэтому фильтруем по префиксу `ADC,` и ловим `ValueError`. Это твой первый протокол — в продвинутой части добавим контрольную сумму.
> Пользователь `pi` по умолчанию состоит в группе `dialout`, поэтому доступ к порту есть без `sudo`.

**Проверка:** крутишь ручку — меняется яркость LED на Pi; прикрыл фоторезистор — меняется `light`.
**Концепты:** UART/Serial между устройствами, текстовый протокол, валидация входных данных, `/dev/serial/by-id`.

---

# Блок E. Датчики

## Урок 12 — DHT11 (температура + влажность)

**Схема:** VCC → 3.3V, GND, DATA → GPIO 13 (если у тебя голый датчик без платки — между DATA и 3.3V резистор 10 кОм).

```python
# ~/lessons/l12_dht.py
import time
import board
import adafruit_dht

dht = adafruit_dht.DHT11(board.D13)

while True:
    try:
        t, h = dht.temperature, dht.humidity
        print(f"T={t:.1f} °C   H={h:.0f} %")
    except RuntimeError as e:
        print("не прочиталось:", e.args[0])   # на Linux это НОРМАЛЬНО
    time.sleep(2)
```

> **Почему часто «не прочиталось».** DHT11 передаёт данные импульсами по 26–70 мкс. На ESP32 процессор целиком твой, а на Linux планировщик может отвлечь процесс посреди чтения — и пакет бьётся. Каждое третье-пятое чтение с ошибкой — норма. Лечится повтором, а не паникой. Это первое живое столкновение с «Linux — не реальное время».

**Проверка:** каждые 2 с температура/влажность, иногда строки с ошибкой. Подыши на датчик — влажность растёт.

---

## Урок 13 — HC-SR04 (ультразвуковой дальномер) + делитель напряжения

**Схема:** VCC → **5V**, GND, TRIG → GPIO 14 (3.3 В датчику хватает), **ECHO → делитель 1к/2к → GPIO 15** (см. раздел 1).

> [!danger] Не пропусти делитель
> Без делителя 5-вольтовый ECHO ударит в GPIO 15. Иногда пин переживает, иногда нет — проверять не стоит.

```python
# ~/lessons/l13_sonar.py
from gpiozero import DistanceSensor, Device
from gpiozero.pins.pigpio import PiGPIOFactory
from time import sleep

Device.pin_factory = PiGPIOFactory()   # точные тайминги через pigpiod

sonar = DistanceSensor(echo=15, trigger=14, max_distance=2.0, queue_len=5)

while True:
    print(f"{sonar.distance * 100:6.1f} см")
    sleep(0.2)
```

`queue_len=5` — gpiozero держит 5 последних замеров и отдаёт среднее. Физику датчика (скорость звука, слепая зона 2 см, «нет эха ≠ свободно») ты уже разобрал в Этапе 7 [[ESP32 - продвинутый гайд]] — всё то же самое.

**Проверка:** ладонь на 10 / 30 / 100 см — числа совпадают с рулеткой ±1–2 см.
**Концепты:** делитель напряжения, согласование уровней 5 В → 3.3 В, pin factory.
**Зачем дальше:** в продвинутой части это **датчик высоты над землёй**, как лидар у настоящих дронов при посадке.

---

## Урок 14 — Шина I2C и BMP280 (давление → высота)

**Схема:** BMP280: VCC → **3.3V**, GND, SDA → GPIO 2 (пин 3), SCL → GPIO 3 (пин 5). Подтяжки на I2C у Pi уже впаяны на плате (1.8 кОм) — ничего не добавляем.

**Шаг 1 — найти устройство на шине:**

```bash
i2cdetect -y 1
```

```
     0  1  2  3  4  5  6  7  8  9  a  b  c  d  e  f
70: -- -- -- -- -- -- 76 --
```

`76` — это BMP280 (бывает `77`, если SDO подтянут к VCC). Пусто — проверь провода и что I2C включён в `raspi-config`.

**Шаг 2 — читать:**

```python
# ~/lessons/l14_bmp280.py
from smbus2 import SMBus
from bmp280 import BMP280
from time import sleep

bmp = BMP280(i2c_dev=SMBus(1), i2c_addr=0x76)

# «ноль» высоты = давление в момент старта (как делает полётный контроллер при арме)
sleep(0.5)
base = sum(bmp.get_pressure() for _ in range(20)) / 20

while True:
    t, p = bmp.get_temperature(), bmp.get_pressure()
    alt = bmp.get_altitude(qnh=base)     # высота относительно точки старта
    print(f"T={t:5.2f} °C   P={p:8.2f} гПа   alt={alt * 100:+6.1f} см")
    sleep(0.2)
```

**Эксперимент:** медленно подними датчик с пола на стол, потом над головой. Изменение давления ~**0.12 гПа на метр** — и BMP280 это видит. Шум ±10–20 см — нормально.

**Проверка:** над головой `alt` ≈ +150…+200 см относительно пола.
**Концепты:** I2C (адреса, шина, `i2cdetect`), давление → высота, «ноль» при старте.

---

## Урок 15 — MPU6050 на уровне регистров

**Схема:** MPU6050 на ту же I2C-шину: VCC → 3.3V, GND, SDA → пин 3, SCL → пин 5. `i2cdetect -y 1` теперь покажет `68` и `76` — два устройства на двух проводах.

Здесь намеренно **без готовой библиотеки**: читаем регистры по даташиту. Это фундамент для полётного контроллера.

```python
# ~/lessons/l15_mpu6050_raw.py
from smbus2 import SMBus
import struct, math, time

ADDR = 0x68
bus = SMBus(1)

who = bus.read_byte_data(ADDR, 0x75)            # WHO_AM_I
print(f"WHO_AM_I = 0x{who:02X}  (оригинал 0x68, клоны бывают 0x70/0x72)")

bus.write_byte_data(ADDR, 0x6B, 0x00)           # PWR_MGMT_1: разбудить (после питания он спит!)
time.sleep(0.1)

while True:
    raw = bus.read_i2c_block_data(ADDR, 0x3B, 14)  # 14 байт: accel XYZ, temp, gyro XYZ
    ax, ay, az, temp, gx, gy, gz = struct.unpack(">7h", bytes(raw))

    # по умолчанию: акселерометр ±2g → 16384 LSB/g, гироскоп ±250 °/с → 131 LSB/(°/с)
    ax, ay, az = ax / 16384, ay / 16384, az / 16384
    gx, gy, gz = gx / 131, gy / 131, gz / 131
    t = temp / 340 + 36.53

    roll = math.degrees(math.atan2(ay, az))
    pitch = math.degrees(math.atan2(-ax, math.sqrt(ay * ay + az * az)))

    print(f"acc g=({ax:+.2f},{ay:+.2f},{az:+.2f})  gyro=({gx:+6.1f},{gy:+6.1f},{gz:+6.1f}) °/с  "
          f"roll={roll:+6.1f}°  pitch={pitch:+6.1f}°  T={t:.1f}")
    time.sleep(0.1)
```

**Разбор:**
- `">7h"` — 7 чисел `int16`, **big-endian** (старший байт первым — так у MPU6050 в даташите). Аналог `BinaryPrimitives.ReadInt16BigEndian` в C#.
- Лёжа на столе: `az ≈ +1.00 g` — это гравитация, `ax, ay ≈ 0`. Акселерометр чувствует «где низ» → из этого угол.
- Гироскоп в покое показывает не ноль, а ±1–3 °/с — **смещение (bias)**. Если его интегрировать, угол «уплывёт». Как с этим бороться — Этап 3 продвинутого гайда.

**Проверка:** наклоняешь плату — `roll`/`pitch` меняются в градусах; трясёшь — углы от акселерометра дико скачут (запомни это, это проблема №1 полётного контроллера).
**Концепты:** регистры, big-endian, акселерометр vs гироскоп, bias.

---

# Блок F. Дисплей (LCD 1602 параллельный)

## Урок 16 — LCD 1602 «Hello Pi»

**Схема (4-битный режим):**

```
  LCD 1602 (16 конт.)     Raspberry Pi
  ──────────────────     ────────────
   1 VSS ─────────────── GND
   2 VDD ─────────────── 5V (пин 2/4)
   3 V0  ── средний вывод потенциометра 10к (крайние: 5V и GND)
   4 RS  ─────────────── GPIO 7  (пин 26)
   5 RW  ─────────────── GND     ← ОБЯЗАТЕЛЬНО
   6 E   ─────────────── GPIO 8  (пин 24)
  11 D4  ─────────────── GPIO 9  (пин 21)
  12 D5  ─────────────── GPIO 10 (пин 19)
  13 D6  ─────────────── GPIO 11 (пин 23)
  14 D7  ─────────────── GPIO 12 (пин 32)
  15 A   ── 5V через 220 Ом (подсветка +)
  16 K   ─────────────── GND   (подсветка −)
```

> **Почему RW на GND — вопрос жизни пинов.** Дисплей питается от 5 В. Если RW «в воздухе» или в режиме чтения, дисплей начнёт **выдавать** 5 В на D4–D7 → прямо в GPIO Pi. RW на GND = дисплей только принимает. Сигналы 3.3 В от Pi контроллер HD44780 понимает (порог «1» около 2.2 В).
> Потенциометр под контраст — второй, не тот, что на Arduino. Если у тебя один — поставь вместо него делитель: V0 → 1 кОм → GND (часто даёт приемлемый контраст).

```python
# ~/lessons/l16_lcd.py
from RPLCD.gpio import CharLCD
import RPi.GPIO as GPIO
import time, socket

lcd = CharLCD(numbering_mode=GPIO.BCM, cols=16, rows=2,
              pin_rs=7, pin_e=8, pins_data=[9, 10, 11, 12])

lcd.clear()
lcd.write_string("Hello Pi!")
start = time.monotonic()
try:
    while True:
        lcd.cursor_pos = (1, 0)
        lcd.write_string(f"uptime {int(time.monotonic() - start):5d} s")
        time.sleep(1)
except KeyboardInterrupt:
    lcd.clear()
    GPIO.cleanup()
```

**Проверка:** «Hello Pi!» и счётчик секунд. Экран горит, но пустой / «квадратики» — **крути контраст** (99% случаев).
**Концепты:** параллельная шина, 4-битный режим, защита GPIO от 5 В.

---

## Урок 17 — LCD-приборная панель

**Схема:** LCD (урок 16) + DHT11 (урок 12) + BMP280 (урок 14). На экране чередуются страницы: климат → давление/высота → IP-адрес.

```python
# ~/lessons/l17_dashboard.py
from RPLCD.gpio import CharLCD
import RPi.GPIO as GPIO
from smbus2 import SMBus
from bmp280 import BMP280
import adafruit_dht, board, subprocess, time

lcd = CharLCD(numbering_mode=GPIO.BCM, cols=16, rows=2,
              pin_rs=7, pin_e=8, pins_data=[9, 10, 11, 12])
dht = adafruit_dht.DHT11(board.D13)
bmp = BMP280(i2c_dev=SMBus(1), i2c_addr=0x76)

def ip():
    out = subprocess.run(["hostname", "-I"], capture_output=True, text=True).stdout.split()
    return out[0] if out else "no network"

def show(line1, line2):
    lcd.clear()
    lcd.write_string(line1[:16])
    lcd.cursor_pos = (1, 0)
    lcd.write_string(line2[:16])

last_t, last_h = None, None
page = 0
while True:
    try:
        last_t, last_h = dht.temperature, dht.humidity
    except RuntimeError:
        pass                                  # оставляем прошлые значения

    if page == 0:
        t = f"{last_t:.0f}C" if last_t is not None else "--"
        h = f"{last_h:.0f}%" if last_h is not None else "--"
        show(f"Temp: {t}", f"Hum:  {h}")
    elif page == 1:
        show(f"P: {bmp.get_pressure():.1f} hPa", f"T2: {bmp.get_temperature():.1f}C")
    else:
        show("IP address:", ip())

    page = (page + 1) % 3
    time.sleep(3)
```

> Обрати внимание: при ошибке DHT11 показываем **последнее хорошее значение**, а не ноль и не падаем. На реальных устройствах так обрабатывают любой ненадёжный датчик. Сравни температуру DHT11 и BMP280 — они разойдутся на 1–2 °C, и это тоже норма (разная точность, разное место на плате).

**Проверка:** три страницы по кругу каждые 3 с.

---

# Блок G. Реле

## Урок 18 — Реле с активным LOW (и проблема 3.3 В)

**Схема:** двухканальный модуль: VCC → 5V, GND, IN1 → GPIO 18, IN2 → GPIO 19.

```python
# ~/lessons/l18_relay.py
from gpiozero import OutputDevice
from time import sleep

# active_high=False: on() → пин LOW → реле ВКЛ. initial_value=False: при старте выключено
relay1 = OutputDevice(18, active_high=False, initial_value=False)
relay2 = OutputDevice(19, active_high=False, initial_value=False)

for r, name in [(relay1, "канал 1"), (relay2, "канал 2")]:
    print(f"{name}: ON");  r.on();  sleep(1.5)
    print(f"{name}: OFF"); r.off(); sleep(0.5)
```

> [!warning] Реле не выключается, хотя пин HIGH?
> Типичная беда модулей с 5-вольтовой логикой на Pi. Вход модуля — светодиод оптрона, запитанный от VCC=5V. Когда Pi выдаёт «HIGH» = 3.3 В, на светодиоде остаётся 5 − 3.3 = 1.7 В — ему иногда хватает, чтобы светиться → реле **залипает включённым**.
> **Решение:** на модулях с перемычкой **JD-VCC** сними её, подай **JD-VCC → 5V** (питание катушек), а **VCC → 3.3V** (питание входов оптронов). Теперь HIGH = 3.3 В = разница 0 В, реле честно отпускает.
> Без перемычки JD-VCC — ставь NPN-транзистор между GPIO и IN.

> `gpiozero` прячет инверсию в `active_high=False` — точно как функции `relayOn()/relayOff()` в ESP32-гайде, только на уровне библиотеки. 220 В по-прежнему **не подключаем**.

**Проверка:** щёлкает канал 1, потом канал 2, светодиоды на модуле загораются в такт.
**Мини-задание:** сделай «накопление» каналов (1 → 1+2 → всё выкл) без `sleep` в главном цикле, через `time.monotonic()`.

---

# Блок H. Pi как сервер: сеть и сервисы Linux

## Урок 19 — Веб-панель на Flask (данные + управление)

**Схема:** DHT11 (13) + BMP280 (I2C) + реле IN1 (18).

```python
# ~/lessons/l19_web.py
from flask import Flask, jsonify
from gpiozero import OutputDevice
from smbus2 import SMBus
from bmp280 import BMP280
import adafruit_dht, board, threading, time

app = Flask(__name__)
relay = OutputDevice(18, active_high=False, initial_value=False)
bmp = BMP280(i2c_dev=SMBus(1), i2c_addr=0x76)
dht = adafruit_dht.DHT11(board.D13)

state = {"temperature": None, "humidity": None, "pressure": None}
lock = threading.Lock()

def sensor_worker():
    """Датчики читает ОДИН фоновый поток — веб-запросы не ждут медленный DHT11."""
    while True:
        try:
            t, h = dht.temperature, dht.humidity
        except RuntimeError:
            t = h = None
        p = bmp.get_pressure()
        with lock:
            if t is not None:
                state["temperature"], state["humidity"] = t, h
            state["pressure"] = round(p, 1)
        time.sleep(2)

PAGE = """<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<h1>SkyPi</h1><pre id="d">...</pre>
<button onclick="fetch('/relay/on')">Реле ВКЛ</button>
<button onclick="fetch('/relay/off')">Реле ВЫКЛ</button>
<script>
setInterval(async () => {
  const r = await fetch('/api/sensors');
  document.getElementById('d').textContent = JSON.stringify(await r.json(), null, 2);
}, 2000);
</script>"""

@app.get("/")
def index():
    return PAGE

@app.get("/api/sensors")
def sensors():
    with lock:
        return jsonify({**state, "relay": relay.is_active})

@app.get("/relay/<cmd>")
def relay_cmd(cmd):
    relay.on() if cmd == "on" else relay.off()
    return jsonify(relay=relay.is_active)

if __name__ == "__main__":
    threading.Thread(target=sensor_worker, daemon=True).start()
    app.run(host="0.0.0.0", port=8080)
```

**Проверка:** на телефоне/ПК `http://skypi.local:8080` — данные обновляются, кнопки щёлкают реле. `http://skypi.local:8080/api/sensors` — чистый JSON.
**Концепты:** HTTP-сервер на Pi, фоновый поток + `Lock` (как `lock {}` в C#), разделение «сбор данных» и «отдача данных».

> Сравни с ESP32 Урок 17: там `server.handleClient()` в `loop()` и датчик читается прямо в обработчике. Здесь — отдельный поток и общее состояние под замком. Этот паттерн «датчики пишут в state → все остальные читают» — основа архитектуры полётного контроллера.

---

## Урок 20 — Автозапуск через systemd + логи в journald

Скрипт, запущенный из SSH, умирает, когда закрываешь терминал. Настоящие сервисы на Linux живут в **systemd** — аналог Windows Service.

```bash
sudo nano /etc/systemd/system/skypi-web.service
```

```ini
[Unit]
Description=SkyPi web panel
After=network-online.target
Wants=network-online.target

[Service]
User=pi
WorkingDirectory=/home/pi/lessons
ExecStart=/home/pi/venv/bin/python l19_web.py
Restart=on-failure
RestartSec=3
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now skypi-web     # включить автозапуск и запустить
systemctl status skypi-web                # жив ли
journalctl -u skypi-web -f                # логи в реальном времени (как tail -f)
sudo reboot                               # проверка: после перезагрузки панель сама поднялась
```

> `PYTHONUNBUFFERED=1` — чтобы `print()` сразу попадал в журнал, а не копился в буфере.
> `Restart=on-failure` — упал с ошибкой → systemd поднимет через 3 с. Это первый кирпич «живучести», в продвинутой части добавим watchdog.

**Проверка:** после `reboot` веб-панель открывается без SSH-входа. Убей процесс (`sudo kill -9 <PID>` из `status`) — через 3 с он снова жив.
**Концепты:** unit-файлы, `enable` vs `start`, journald, авто-рестарт.

---

## Урок 21 — Капстоун: станция мониторинга с историей

Собираем всё базовое в один сервис:

```
DHT11 + BMP280 + фоторезистор (Arduino) + PIR
        ↓ фоновые потоки → общий state
        ├── LCD 1602 (локально, 2 страницы)
        ├── SQLite (история раз в 10 с)
        ├── Flask: /api/now, /api/history, страница с графиком
        └── PIR → бипер + запись события в БД
запускается systemd, переживает перезагрузку
```

```python
# ~/lessons/l21_station.py
import sqlite3, threading, time, serial, subprocess
from flask import Flask, jsonify, request
from gpiozero import MotionSensor, Buzzer
from RPLCD.gpio import CharLCD
import RPi.GPIO as GPIO
from smbus2 import SMBus
from bmp280 import BMP280
import adafruit_dht, board

DB = "/home/pi/lessons/station.db"
SERIAL_PORT = "/dev/ttyUSB0"

state = {"temperature": None, "humidity": None, "pressure": None, "light": None, "motion_count": 0}
lock = threading.Lock()

def db():
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS readings(
        ts INTEGER, temperature REAL, humidity REAL, pressure REAL, light INTEGER)""")
    con.execute("CREATE TABLE IF NOT EXISTS events(ts INTEGER, kind TEXT)")
    return con

# ---------- потоки-сборщики ----------
def climate_worker():
    dht = adafruit_dht.DHT11(board.D13)
    bmp = BMP280(i2c_dev=SMBus(1), i2c_addr=0x76)
    while True:
        try:
            t, h = dht.temperature, dht.humidity
        except RuntimeError:
            t = h = None
        p = bmp.get_pressure()
        with lock:
            if t is not None:
                state["temperature"], state["humidity"] = t, h
            state["pressure"] = round(p, 1)
        time.sleep(2)

def arduino_worker():
    while True:
        try:
            with serial.Serial(SERIAL_PORT, 115200, timeout=1) as ser:
                while True:
                    line = ser.readline().decode(errors="ignore").strip()
                    if line.startswith("ADC,"):
                        _, _pot, ldr = line.split(",")
                        with lock:
                            state["light"] = int(ldr)
        except (serial.SerialException, ValueError):
            with lock:
                state["light"] = None
            time.sleep(2)                 # Arduino отключили — ждём и переподключаемся

def logger_worker():
    con = db()
    while True:
        time.sleep(10)
        with lock:
            s = dict(state)
        con.execute("INSERT INTO readings VALUES (?,?,?,?,?)",
                    (int(time.time()), s["temperature"], s["humidity"], s["pressure"], s["light"]))
        con.commit()

def lcd_worker():
    lcd = CharLCD(numbering_mode=GPIO.BCM, cols=16, rows=2,
                  pin_rs=7, pin_e=8, pins_data=[9, 10, 11, 12])
    page = 0
    while True:
        with lock:
            s = dict(state)
        lcd.clear()
        if page == 0:
            lcd.write_string(f"T:{s['temperature'] or '--'}C H:{s['humidity'] or '--'}%"[:16])
            lcd.cursor_pos = (1, 0)
            lcd.write_string(f"P:{s['pressure'] or '--'} L:{s['light'] or '--'}"[:16])
        else:
            ip = (subprocess.run(["hostname", "-I"], capture_output=True, text=True).stdout.split() or ["-"])[0]
            lcd.write_string(f"Motion: {s['motion_count']}"[:16])
            lcd.cursor_pos = (1, 0)
            lcd.write_string(ip[:16])
        page ^= 1
        time.sleep(3)

# ---------- PIR ----------
pir, bz = MotionSensor(4), Buzzer(23)
def on_motion():
    with lock:
        state["motion_count"] += 1
    bz.beep(0.05, 0.05, n=2)
    con = db()
    con.execute("INSERT INTO events VALUES (?, 'motion')", (int(time.time()),))
    con.commit(); con.close()
pir.when_motion = on_motion

# ---------- веб ----------
app = Flask(__name__)

@app.get("/api/now")
def now():
    with lock:
        return jsonify(state)

@app.get("/api/history")
def history():
    minutes = int(request.args.get("minutes", 60))
    con = db()
    rows = con.execute("SELECT ts, temperature, humidity, pressure, light FROM readings "
                       "WHERE ts > ? ORDER BY ts", (int(time.time()) - minutes * 60,)).fetchall()
    con.close()
    return jsonify([dict(zip(["ts", "temperature", "humidity", "pressure", "light"], r)) for r in rows])

@app.get("/")
def index():
    return """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<h2>SkyPi Station</h2><pre id="now"></pre><canvas id="c"></canvas>
<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
<script>
async function load(){
  document.getElementById('now').textContent = JSON.stringify(await (await fetch('/api/now')).json(), null, 1);
  const h = await (await fetch('/api/history?minutes=120')).json();
  const labels = h.map(r => new Date(r.ts*1000).toLocaleTimeString());
  if (window.ch) ch.destroy();
  window.ch = new Chart(document.getElementById('c'), {type:'line', data:{labels, datasets:[
    {label:'°C', data:h.map(r=>r.temperature)}, {label:'%', data:h.map(r=>r.humidity)}]}});
}
load(); setInterval(load, 10000);
</script>"""

if __name__ == "__main__":
    db().close()
    for w in (climate_worker, arduino_worker, logger_worker, lcd_worker):
        threading.Thread(target=w, daemon=True).start()
    app.run(host="0.0.0.0", port=8080)
```

Оформи его как сервис (копия unit-файла из Урока 20 с `ExecStart=... l21_station.py`, имя `skypi-station`) и отключи `skypi-web`, чтобы они не делили порт 8080: `sudo systemctl disable --now skypi-web`.

**Проверка:**
- LCD показывает две страницы;
- `http://skypi.local:8080` — текущие значения и график за 2 часа (через 10–20 минут появятся точки);
- выдерни USB Arduino — `light` становится `null`, сервис не падает; вставь обратно — значения вернулись;
- `sudo reboot` — всё поднялось само.

> **Мост к продвинутому уровню.** Посмотри на архитектуру: несколько независимых потоков-«драйверов» пишут в общий `state`, потребители (LCD, БД, веб) только читают. Каждый датчик может отвалиться, а система продолжает жить. Полётный контроллер устроен **точно так же** — только добавится контур управления, который должен успевать 200 раз в секунду, и цена ошибки станет выше.

---

## Чеклист завершения Этапа 1

- [ ] Урок 0: ОС записана, захожу по SSH, venv работает, `pigpiod` запущен
- [ ] Уроки 1–2: читаю здоровье платы, дёргаю пин из shell (`pinctrl`)
- [ ] Уроки 3–5: LED, светофор, RGB; понимаю аппаратный vs программный PWM
- [ ] Уроки 6–7: звуковые коды и мелодия
- [ ] Уроки 8–10: кнопки событиями, долгое нажатие, охрана на PIR/ИК/касании
- [ ] Урок 11: Arduino как АЦП по USB-serial, свой текстовый протокол
- [ ] Уроки 12–13: DHT11 с повторами, HC-SR04 через делитель
- [ ] Уроки 14–15: I2C, BMP280 → высота, MPU6050 на регистрах
- [ ] Уроки 16–17: LCD 1602 без убийства GPIO, приборная панель
- [ ] Урок 18: реле, и я знаю про проблему 3.3 В и JD-VCC
- [ ] Уроки 19–21: Flask API, systemd, SQLite, станция переживает перезагрузку и отвал датчиков

Когда всё отмечено — ты понимаешь GPIO на Linux, события и потоки, I2C, UART, согласование уровней, systemd и журнал. Переходи к [[Raspberry Pi - продвинутый гайд (полётный контроллер)|полётному контроллеру]].

---

## Частые проблемы

| Симптом | Причина / решение |
|---|---|
| `ssh: Could not resolve hostname skypi.local` | mDNS не работает в сети → найди IP в роутере. Или Pi ещё грузится (первый старт до 2–3 мин) |
| `externally-managed-environment` при `pip install` | не активирован venv: `source ~/venv/bin/activate` |
| `ModuleNotFoundError: gpiozero` в venv | venv создан без `--system-site-packages` — пересоздай |
| `pigpio: Can't connect to pigpio at localhost(8888)` | не запущен демон: `sudo systemctl start pigpiod` |
| Случайные зависания/перезагрузки, `throttled≠0x0` | слабое питание — нормальный БП 2.5 А и короткий кабель |
| `i2cdetect` пустой | I2C не включён (`raspi-config`), перепутаны SDA/SCL, датчик на 5V вместо 3.3V |
| `OSError: [Errno 121] Remote I/O error` | устройство не отвечает по этому адресу: проверь `i2cdetect`, провода, `0x76` vs `0x77` |
| DHT11: частые `RuntimeError` | для Linux нормально, повторяй чтение; если 100% ошибок — проверь пин и подтяжку 10 кОм |
| HC-SR04 показывает ерунду/максимум | нет общей земли, перепутаны TRIG/ECHO, не запущен pigpio, мягкая поверхность перед датчиком |
| LCD светится, но пустой / «квадратики» | крути контраст V0; проверь RS/E/D4–D7 и что RW на GND |
| Реле не отпускает | 5-вольтовый вход модуля на 3.3 В логике — раздели JD-VCC (5V) и VCC (3.3V), см. Урок 18 |
| `Permission denied: /dev/ttyUSB0` | пользователь не в группе `dialout`: `sudo usermod -aG dialout $USER`, перелогинься |
| Порт Arduino то `ttyUSB0`, то `ttyUSB1` | используй путь из `/dev/serial/by-id/...` |
| `GPIO busy` / `pin already in use` | пин держит другой процесс (например, сервис из Урока 20): `systemctl stop ...` |
| Время на Pi неправильное | у Pi 2 нет RTC, время приходит по NTP — нужна сеть; проверь `timedatectl` |
