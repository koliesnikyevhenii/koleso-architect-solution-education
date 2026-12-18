# SkyPi — полётный контроллер на Raspberry Pi 2 (продвинутый трек)

> [!info] Где мы
> **Этап 1** (базовый уровень) — [[Raspberry Pi — детальный гайд основы]]: GPIO, события, I2C, UART, LCD, реле, Flask, systemd. Без него не начинай.
> Здесь — **Этапы 2–9**: собираем настоящий полётный контроллер (flight controller, FC) на столе. Без пропеллеров: вместо моторов работают сервоприводы, «мотор» и реле питания, а наклоны делаешь рукой.
> Параллельные треки: [[ESP32 - продвинутый гайд]] (сеть, робот-машинка) и [[Arduino Uno Kit — паралельний трек (актуатори, HMI, сенсори)]].

---

# Этап 0. Что такое полётный контроллер и что мы строим

## Что делает любой FC — от Betaflight до марсианского вертолёта

```
 ┌──────────┐   ┌───────────┐   ┌────────────┐   ┌──────────┐   ┌────────────┐
 │ ДАТЧИКИ  │ → │  ОЦЕНКА   │ → │ РЕГУЛЯТОР  │ → │  МИКСЕР  │ → │  ПРИВОДЫ   │
 │ IMU,баро,│   │ «где я и  │   │ PID: как   │   │ roll/pitch│  │ сервы,     │
 │ сонар    │   │ как стою» │   │ исправить  │   │ → каналы │   │ моторы     │
 └──────────┘   └───────────┘   └────────────┘   └──────────┘   └────────────┘
                                      ↑
                     ┌────────────────┴───────────────┐
                     │  ПИЛОТ: RC-пульт, режимы, арм  │
                     │  ЗЕМЛЯ: телеметрия, параметры  │
                     └────────────────────────────────┘
           и всё это 100–8000 раз в секунду, с одинаковым интервалом
```

| Система | Частота основного контура | Железо |
|---|---|---|
| Betaflight (FPV-гонки) | до 8 кГц (гироскоп), 4 кГц PID | STM32F4/F7/H7, без ОС |
| ArduPilot на обычном FC | 400 Гц | STM32 + ChibiOS (RTOS) |
| ArduPilot на **Linux** (Raspberry Pi + плата Navio2) | 400 Гц | Raspberry Pi 3/4, Linux с RT-патчем |
| **SkyPi (мы)** | **200 Гц** (минимум 100) | Raspberry Pi 2, обычный Linux, Python |

Главный вывод таблицы: **Linux-автопилоты существуют и летают** (ArduPilot официально поддерживает Navio2 на Raspberry Pi). Но всё упирается в одно — **детерминизм**. Поэтому Этап 2 целиком про время, а не про полёт.

## Что конкретно собираем: стенд «SkyPi»

Два варианта механики из одних и тех же деталей:

| Вариант | Где MPU6050 | Что происходит | Зачем |
|---|---|---|---|
| **А. «Самолёт»** | на основании («фюзеляже») | наклоняешь макет рукой → сервы отклоняют бумажные элероны / руль высоты, чтобы вернуть его в горизонт | режимы, миксер, арминг, failsafe, телеметрия — логика настоящего FC для самолёта |
| **Б. «Платформа»** | на качалке сервопривода | наклоняешь основание → серва держит площадку ровно | **замкнутый контур**: только тут PID можно реально настроить и увидеть колебания |

Начинаем с Б на одной оси (Этап 5), потом переходим к А (Этапы 6–8). Код общий, отличается только конфиг.

```
 Вариант Б (одна ось), вид сбоку:

        [MPU6050]  ← приклеен к площадке
      ═════════════  площадка (картон/фанера) на качалке
            ║
         ┌──╨──┐
         │SG90 │  ← корпус серво приклеен к основанию
         └─────┘
   ═══════════════════  основание — его наклоняешь рукой
```

## Карта пинов стенда

Почти совпадает с базовой картой — стенд собирается из той же макетки. Изменения: **сервы на 18/19** (аппаратный PWM), реле переехало на 20.

| Роль в FC | Компонент | GPIO (BCM) | Физ. пин |
|---|---|---|---|
| IMU | MPU6050 | I2C 2/3 | 3 / 5 |
| Барометр | BMP280 | I2C 2/3 | 3 / 5 |
| Дальномер вниз | HC-SR04 TRIG / ECHO (делитель!) | 14 / 15 | 8 / 10 |
| Серво 1 (элероны / левый элевон / платформа) | SG90 | 18 | 12 |
| Серво 2 (руль высоты / правый элевон) | SG90 | 19 | 35 |
| «Мотор» (газ = яркость) | зелёный LED | 22 | 15 |
| Реле «силовое питание моторов» | реле IN1 | 20 | 38 |
| Бипер | активный buzzer | 23 | 16 |
| Статус | RGB-светодиод | 5 / 6 / 26 | 29 / 31 / 37 |
| Ошибка | красный LED | 17 | 11 |
| Кнопка ARM | кнопка | 16 | 36 |
| RC-приёмник | Arduino Uno (джойстик + потенциометр + датчик напряжения) | USB | — |

## Питание стенда

```
 БП 5V 2.5A ──micro-USB──► Raspberry Pi 2 ──USB──► Arduino (RC-приёмник)

 Отдельный 5V (повербанк / MP1584EN от 18650 / модуль питания MB102)
     │
     ├──► VCC серво 1 ─┐
     ├──► VCC серво 2 ─┤  + конденсатор 470–1000 мкФ между 5V и GND прямо у серв
     └──► VCC реле ────┘
     GND ───────────────── GND Raspberry Pi   ← ОБЩАЯ ЗЕМЛЯ обязательна
```

> [!danger] Сервы не питаем от пина 5V Raspberry Pi
> Одна SG90 в момент рывка берёт 300–700 мА. Пин 5V Pi идёт через предохранитель от того же БП — Pi получит просадку (`vcgencmd get_throttled` → `0x50005`), I2C начнёт сбоить, в худшем случае перезагрузка. Сигнальный провод серво (оранжевый) — к GPIO, питание — отдельно, земли — вместе. 3.3 В сигнала SG90 понимает.

## Структура проекта

```
~/skypi/
├── params.json              ← «EEPROM»: сохранённые параметры (PID и т.д.)
├── logs/                    ← blackbox CSV
└── skypi/
    ├── __init__.py
    ├── config.py            ← пины, частоты, дефолтные параметры
    ├── params.py            ← параметры с сохранением на диск
    ├── loop.py              ← фиксированная частота + статистика джиттера
    ├── drivers/
    │   ├── __init__.py
    │   └── mpu6050.py       ← драйвер IMU на регистрах
    ├── estimator.py         ← комплементарный фильтр
    ├── altitude.py          ← поток: барометр + сонар → высота
    ├── pid.py
    ├── outputs.py           ← сервы через pigpio + миксер
    ├── rc.py                ← поток: RC-кадры от Arduino, детект потери связи
    ├── blackbox.py          ← поток: запись телеметрии в CSV
    ├── mavlink_link.py      ← поток: MAVLink ↔ QGroundControl
    └── main.py              ← сам полётный контроллер
```

```bash
mkdir -p ~/skypi/skypi/drivers ~/skypi/logs
touch ~/skypi/skypi/__init__.py ~/skypi/skypi/drivers/__init__.py
source ~/venv/bin/activate
pip install smbus2 pyserial bmp280 pymavlink paho-mqtt
sudo apt install -y python3-systemd stress-ng
```

Запуск модулей — из `~/skypi`: `python -m skypi.main`.

## Что докупить под трек

- ⬜ **Второй SG90** (один есть в Uno-наборе). Важно — **позиционный**, не «360°».
- ⬜ **Pan-tilt кронштейн под SG90** (~2$) — двухосевая платформа для варианта Б.
- ⬜ Электролит **470–1000 мкФ / 10–16 В** — в питание серв.
- ⬜ Отдельный **5V источник** для серв: MP1584EN уже в планах робота, или модуль питания MB102.
- ⬜ Опционально: **T-Cobbler** для гребёнки, **ADS1115** (если захочешь убрать Arduino).
- ✅ Уже есть: MPU6050, BMP280, HC-SR04, джойстик, потенциометр, датчик напряжения, реле, Arduino Uno.

---

# Этап 2. Контур реального времени (1 неделя)

Цель:

> Добиться, чтобы цикл 200 Гц на Linux + Python выполнялся **ровно**, и уметь это доказать цифрами.

## Урок 22 — Фиксированная частота и измерение джиттера

**Джиттер** — разброс интервала между итерациями. Для PID это не косметика: регулятор считает, что прошло 5 мс, а прошло 12 — значит, D-составляющая врёт в 2.4 раза, интеграл тоже.

```python
# ~/skypi/skypi/loop.py
import time

class RateLoop:
    """Цикл фиксированной частоты. Считает время от ПЛАНОВОЙ точки, а не от «сейчас»,
    поэтому ошибки не накапливаются (как таймер с фиксированным периодом, а не delay())."""

    def __init__(self, hz):
        self.period = 1.0 / hz
        self.next_t = time.perf_counter()
        self.last = self.next_t
        self.overruns = 0

    def wait(self):
        self.next_t += self.period
        now = time.perf_counter()
        if self.next_t > now:
            time.sleep(self.next_t - now)
        else:
            self.overruns += 1          # не успели — не пытаемся «догнать» пачкой итераций
            self.next_t = now
        t = time.perf_counter()
        dt, self.last = t - self.last, t
        return dt


def jitter_report(dts, hz):
    ms = sorted(d * 1000 for d in dts)
    q = lambda p: ms[int(p * (len(ms) - 1))]
    return (f"цель {1000 / hz:.2f} мс | min {ms[0]:.2f} | median {q(0.5):.2f} | "
            f"p99 {q(0.99):.2f} | p99.9 {q(0.999):.2f} | max {ms[-1]:.2f}")
```

```python
# ~/skypi/jitter_test.py
import sys
from skypi.loop import RateLoop, jitter_report

HZ = int(sys.argv[1]) if len(sys.argv) > 1 else 200
loop = RateLoop(HZ)
dts = [loop.wait() for _ in range(HZ * 20)]     # 20 секунд
print(jitter_report(dts[1:], HZ), "| overruns", loop.overruns)
```

```bash
cd ~/skypi && python jitter_test.py 200
```

**Проверка:** запиши свои цифры в таблицу — это «до» для Урока 24.

| Условия | median | p99 | max | overruns |
|---|---|---|---|---|
| тишина, 200 Гц | | | | |
| под нагрузкой (Урок 23) | | | | |
| после тюнинга (Урок 24) | | | | |

**Концепты:** `perf_counter` (монотонный, высокое разрешение), плановое время vs «сейчас», перцентили вместо среднего. Среднее всегда красивое — самолёт падает из-за **p99.9 и max**.

---

## Урок 23 — Ломаем тайминг нагрузкой

В одном SSH-окне запусти тест, во втором — нагрузку:

```bash
stress-ng --cpu 4 --timeout 30s                 # все ядра на 100%
stress-ng --io 2 --hdd 1 --timeout 30s          # диск (SD-карта!) и прерывания
ping -f -s 1400 skypi.local                     # (с ПК, если есть Linux/WSL) — сетевые прерывания
```

Добавь в сам цикл реальную работу — чтение IMU (драйвер из Урока 25 можно взять заранее или прочитать 14 байт напрямую, как в Уроке 15):

```python
from smbus2 import SMBus
bus = SMBus(1)
bus.write_byte_data(0x68, 0x6B, 0x01)
def work():
    bus.read_i2c_block_data(0x68, 0x3B, 14)
```

**Что увидишь (ориентиры, у тебя будут свои):** в тишине max ~6–8 мс при цели 5, под `stress-ng --cpu 4` max улетает в десятки миллисекунд, а при записи на SD бывают паузы 50–100+ мс.

> **Скорость I2C.** По умолчанию шина 100 кГц: 14 байт MPU6050 читаются ~1.6 мс — треть бюджета 5 мс! Подними до 400 кГц: в `/boot/firmware/config.txt` строку `dtparam=i2c_arm=on` замени на `dtparam=i2c_arm=on,i2c_arm_baudrate=400000` и перезагрузись. Чтение станет ~0.4 мс. Замерь и то и другое.

**Концепты:** планировщик, прерывания, I/O как главный враг реального времени, стоимость шины.

---

## Урок 24 — Приручаем Linux: ядро 3 только для контура

У Pi 2 **четыре ядра**. Отдадим одно целиком полётному контуру — именно так делают на Linux-автопилотах.

**1. Изолировать ядро 3 от планировщика** — добавь в конец **единственной строки** `/boot/firmware/cmdline.txt` (на старых образах — `/boot/cmdline.txt`):

```
 isolcpus=3 nohz_full=3 rcu_nocbs=3
```

**2. Зафиксировать частоту CPU** (иначе governor `ondemand` меняет частоту на лету, и время итерации «плавает»):

```bash
echo performance | sudo tee /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor
cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq   # 900000
```

**3. В коде — привязка к ядру и real-time приоритет:**

```python
import os, gc

os.sched_setaffinity(0, {3})                                  # этот поток — только на ядре 3
os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(50))   # RT-приоритет (нужен root/CAP_SYS_NICE)
gc.collect()
gc.freeze()        # всё созданное при инициализации сборщик мусора больше не сканирует
```

```bash
sudo reboot
cd ~/skypi && sudo /home/pi/venv/bin/python jitter_test_rt.py   # тест с тремя строками выше в начале
```

> [!warning] SCHED_FIFO — острый инструмент
> RT-поток с приоритетом 50 вытесняет почти всё. Если он зациклится без `sleep`, ядро 3 умрёт для остальных. Спасает то, что ядро изолировано, и встроенный предохранитель Linux (`/proc/sys/kernel/sched_rt_runtime_us` — RT-задачам оставляется 95% времени). Никогда не делай busy-loop в RT-потоке на неизолированном ядре.

> **Потоки и `sched_setaffinity(0, ...)`.** В Linux это действует на **текущий поток**, а новые потоки наследуют настройки создателя. Поэтому порядок в `main.py` такой: сначала главный поток ставит себе ядра `{0,1,2}` и запускает все фоновые потоки (они наследуют `{0,1,2}`), потом переводит **только себя** на ядро 3 и в FIFO.

> **GIL — последний враг.** Даже на своём ядре Python-поток контура ждёт GIL, пока другой Python-поток (MAVLink, blackbox) делает работу. Интервал переключения по умолчанию 5 мс (`sys.getswitchinterval()`). Фоновые потоки должны почти всё время спать или ждать I/O. Если телеметрия начнёт мешать — вынеси её в **отдельный процесс** (так устроен PX4: модули общаются через шину сообщений uORB, а не через общую память одного процесса).

**Проверка:** снова заполни таблицу из Урока 22. Цель этапа: **p99 < 6 мс, max < 10 мс** на 200 Гц под `stress-ng --cpu 3` (на ядрах 0–2). Не выходит — снижай до 100 Гц: для сервоприводов этого с запасом.

### Три вещи, которые стоит вынести из этапа

1. **Средний интервал ничего не значит.** Считай перцентили и максимум, всегда под нагрузкой.
2. **Linux можно сделать почти детерминированным** изоляцией ядра, фиксированной частотой и RT-приоритетом. «Почти» — ключевое слово: поэтому в Этапе 6 будет защита на случай, если контур всё-таки подвиснет.
3. **Самое медленное — I/O.** Шина I2C, SD-карта, сеть. Контур не пишет на диск и не ходит в сеть сам — только кладёт данные в очередь для фоновых потоков.

---

# Этап 3. Оценка ориентации (1–2 недели)

Цель:

> Получить крен и тангаж, которые **не дрожат от вибраций и не уплывают со временем**.

## Урок 25 — Драйвер MPU6050 и калибровка гироскопа

```python
# ~/skypi/skypi/drivers/mpu6050.py
import struct, time
from smbus2 import SMBus

PWR_MGMT_1, SMPLRT_DIV, CONFIG = 0x6B, 0x19, 0x1A
GYRO_CONFIG, ACCEL_CONFIG, ACCEL_XOUT_H, WHO_AM_I = 0x1B, 0x1C, 0x3B, 0x75


class MPU6050:
    ACC_LSB = 16384.0      # ±2 g
    GYR_LSB = 65.5         # ±500 °/с

    def __init__(self, bus=1, addr=0x68):
        self.bus, self.addr = SMBus(bus), addr
        who = self.bus.read_byte_data(addr, WHO_AM_I)
        if who != 0x68:
            print(f"[mpu] WHO_AM_I=0x{who:02X} — вероятно клон (MPU6500/6000), продолжаем")
        self.bus.write_byte_data(addr, PWR_MGMT_1, 0x01)    # проснуться, тактирование от PLL гироскопа X
        time.sleep(0.1)
        self.bus.write_byte_data(addr, CONFIG, 0x03)        # цифровой ФНЧ ~44 Гц — режет вибрации
        self.bus.write_byte_data(addr, SMPLRT_DIV, 4)       # 1 кГц / (1+4) = 200 Гц
        self.bus.write_byte_data(addr, GYRO_CONFIG, 0x08)   # ±500 °/с
        self.bus.write_byte_data(addr, ACCEL_CONFIG, 0x00)  # ±2 g
        self.gyro_bias = (0.0, 0.0, 0.0)
        self.errors = 0

    def read_raw(self):
        d = self.bus.read_i2c_block_data(self.addr, ACCEL_XOUT_H, 14)
        return struct.unpack(">7h", bytes(d))      # ax, ay, az, temp, gx, gy, gz

    def read(self):
        """ускорения в g, угловые скорости в °/с (без смещения), температура в °C"""
        ax, ay, az, t, gx, gy, gz = self.read_raw()
        bx, by, bz = self.gyro_bias
        return (ax / self.ACC_LSB, ay / self.ACC_LSB, az / self.ACC_LSB,
                gx / self.GYR_LSB - bx, gy / self.GYR_LSB - by, gz / self.GYR_LSB - bz,
                t / 340.0 + 36.53)

    def calibrate_gyro(self, n=600, max_motion=2000):
        """Плата должна лежать НЕПОДВИЖНО. Если трясли — калибровку повторяем."""
        while True:
            samples = []
            for _ in range(n):
                _, _, _, _, gx, gy, gz = self.read_raw()
                samples.append((gx, gy, gz))
                time.sleep(0.002)
            spread = max(max(s[i] for s in samples) - min(s[i] for s in samples) for i in range(3))
            if spread < max_motion:
                break
            print("[mpu] плату двигали во время калибровки — повторяю")
        self.gyro_bias = tuple(sum(s[i] for s in samples) / n / self.GYR_LSB for i in range(3))
        return self.gyro_bias
```

```python
# ~/skypi/l25_imu.py
import time
from skypi.drivers.mpu6050 import MPU6050

imu = MPU6050()
print("Не трогай плату 2 секунды...")
print("bias °/с:", [round(b, 2) for b in imu.calibrate_gyro()])

gyro_roll = 0.0
t0 = last = time.perf_counter()
while True:
    ax, ay, az, gx, gy, gz, temp = imu.read()
    now = time.perf_counter(); dt, last = now - last, now
    gyro_roll += gx * dt                           # чистое интегрирование гироскопа
    if now - t0 > 0.5:
        t0 = now
        print(f"gx={gx:+6.2f} °/с   gyro_roll={gyro_roll:+7.2f}°   T={temp:.1f}")
    time.sleep(0.005)
```

**Эксперимент:** оставь плату лежать 5 минут и смотри на `gyro_roll`. Даже после калибровки он медленно уплывает (смещение гироскопа зависит от температуры). Подержи датчик в ладони — уплывёт быстрее.

**Концепты:** настройка регистров под задачу (ФНЧ, диапазоны), калибровка смещения, дрейф при интегрировании.

---

## Урок 26 — Комплементарный фильтр

Два датчика с противоположными недостатками:

| | Акселерометр | Гироскоп |
|---|---|---|
| Кратковременно | ❌ шумит, любая вибрация и ускорение = «наклон» | ✅ точный и гладкий |
| Долговременно | ✅ всегда знает, где низ | ❌ уплывает из-за интегрирования |

Идея: **гироскоп отвечает за быстрое, акселерометр медленно подтягивает к правде.**

```
roll = α · (roll + gx·dt)  +  (1 − α) · roll_по_акселерометру
        └── 98% гироскоп ──┘   └──── 2% акселерометр ────┘
```

```python
# ~/skypi/skypi/estimator.py
import math

class Attitude:
    """Комплементарный фильтр. alpha=0.98 при 200 Гц ≈ постоянная времени 0.25 с."""

    def __init__(self, alpha=0.98):
        self.alpha = alpha
        self.roll = self.pitch = 0.0
        self.ready = False

    def update(self, ax, ay, az, gx, gy, dt):
        acc_roll = math.degrees(math.atan2(ay, az))
        acc_pitch = math.degrees(math.atan2(-ax, math.hypot(ay, az)))
        if not self.ready:                      # первое значение — сразу по акселерометру
            self.roll, self.pitch, self.ready = acc_roll, acc_pitch, True
            return self.roll, self.pitch

        # если модуль ускорения далёк от 1 g — плату трясут/разгоняют, акселерометру почти не верим
        g = math.sqrt(ax * ax + ay * ay + az * az)
        a = self.alpha if abs(g - 1.0) < 0.15 else 0.999

        self.roll = a * (self.roll + gx * dt) + (1 - a) * acc_roll
        self.pitch = a * (self.pitch + gy * dt) + (1 - a) * acc_pitch
        return self.roll, self.pitch
```

> **Проверь знаки** — это 50% багов полётных контроллеров. Наклони плату вправо: `acc_roll` растёт, и `gx` в момент наклона положительный. Если знаки разошлись (зависит от того, как приклеен модуль) — поменяй знак у `gx` или `gy`. Иначе фильтр будет тянуть в разные стороны и угол «поплывёт» при каждом движении.

**Постоянная времени:** τ = α·dt / (1 − α). При 200 Гц и α=0.98: τ ≈ 0.25 с. Меньше α — быстрее доверяешь акселерометру (дрожит), больше — дольше живёшь на гироскопе (медленнее исправляется дрейф).

## Урок 27 — Эксперимент «вибростенд»

Пиши в CSV **три** угла одновременно: только акселерометр, только гироскоп, фильтр. Потом постучи пальцем по столу, потряси, наклони на 30° и подержи минуту.

```python
# ~/skypi/l27_compare.py
import csv, math, time
from skypi.drivers.mpu6050 import MPU6050
from skypi.estimator import Attitude
from skypi.loop import RateLoop

imu, att, loop = MPU6050(), Attitude(), RateLoop(200)
imu.calibrate_gyro()
gyro_only = 0.0
with open("compare.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["t", "acc_roll", "gyro_roll", "filtered_roll"])
    t0 = time.perf_counter()
    for _ in range(200 * 60):                      # минута
        dt = loop.wait()
        ax, ay, az, gx, gy, gz, _ = imu.read()
        gyro_only += gx * dt
        roll, _ = att.update(ax, ay, az, gx, gy, dt)
        w.writerow([round(time.perf_counter() - t0, 4),
                    round(math.degrees(math.atan2(ay, az)), 2), round(gyro_only, 2), round(roll, 2)])
print("готово: compare.csv")
```

На ПК:

```powershell
scp pi@skypi.local:~/skypi/compare.csv .
```

```python
# на ПК: pip install pandas matplotlib
import pandas as pd, matplotlib.pyplot as plt
df = pd.read_csv("compare.csv")
df.plot(x="t", y=["acc_roll", "gyro_roll", "filtered_roll"], figsize=(12, 5), grid=True)
plt.show()
```

**Проверка:** на графике синий (акселерометр) — ёжик на каждом стуке, оранжевый (гироскоп) — гладкий, но ползёт, зелёный (фильтр) — гладкий и не ползёт. Этот график стоит вклеить сюда в заметку.

> **Дальше — по желанию:** фильтр Маджвика/Махони (`pip install ahrs`, класс `ahrs.filters.Madgwick`) даёт полную ориентацию в кватернионах, включая рыскание (yaw) — но yaw без магнитометра всё равно уплывает. Для крена/тангажа комплементарного фильтра достаточно, и ты понимаешь в нём каждую строку.

### Три вещи, которые стоит вынести из этапа

1. **Ни один датчик не говорит правду один.** Оценка ориентации — это всегда слияние разных датчиков (sensor fusion).
2. **Вибрация — враг номер один.** Поэтому у настоящих FC плата IMU на резиновых демпферах, а в прошивке стоят ФНЧ и notch-фильтры на частоты моторов.
3. **Знаки и оси проверяются руками до первого запуска регулятора.** Перепутанный знак = контроллер, который с полной силой делает хуже.

---

# Этап 4. Приводы: сервоприводы и миксер (1 неделя)

## Урок 28 — Серво через pigpio (аппаратные тайминги)

Серво управляется **шириной импульса** 1000–2000 мкс, импульс раз в 20 мс (50 Гц). Подробно физику ты разбирал в Этапе 7 [[ESP32 - продвинутый гайд]]. На Pi программный PWM для серв не годится: джиттер Linux превращается в дрожание качалки. `pigpio` генерирует импульсы через DMA — процессор в этом не участвует.

```python
# ~/skypi/skypi/outputs.py
def clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


class Servo:
    """x = −1..+1 → импульс center ± travel мкс. Как «endpoints/trim/reverse» в пульте или ArduPilot."""

    def __init__(self, pi, pin, center=1500, travel=400, reverse=False, min_us=1000, max_us=2000):
        self.pi, self.pin = pi, pin
        self.center, self.travel, self.reverse = center, travel, reverse
        self.min_us, self.max_us = min_us, max_us
        self.us = center

    def set(self, x):
        x = clamp(x, -1.0, 1.0)
        if self.reverse:
            x = -x
        self.us = int(clamp(self.center + x * self.travel, self.min_us, self.max_us))
        self.pi.set_servo_pulsewidth(self.pin, self.us)

    def off(self):
        self.pi.set_servo_pulsewidth(self.pin, 0)      # 0 = перестать слать импульсы (серва «отпущена»)


def mix(airframe, roll, pitch):
    """roll/pitch = −1..1 от регулятора → значения для серво 1 и серво 2"""
    if airframe == "plane":                  # серво1 = элероны, серво2 = руль высоты
        return roll, pitch
    if airframe == "wing":                   # летающее крыло: два элевона
        left, right = pitch + roll, pitch - roll
        k = max(1.0, abs(left), abs(right))  # не обрезаем, а масштабируем — пропорция сохраняется
        return left / k, right / k
    raise ValueError(airframe)
```

```python
# ~/skypi/l28_servo.py
import pigpio, time
from skypi.outputs import Servo

pi = pigpio.pi()
assert pi.connected, "sudo systemctl start pigpiod"
s1 = Servo(pi, 18)
try:
    for x in [0, -1, 0, 1, 0, -0.5, 0.5, 0]:
        print(f"x={x:+.1f}")
        s1.set(x)
        time.sleep(0.8)
    for i in range(400):                     # плавная «синусоида»
        import math
        s1.set(math.sin(i / 40))
        time.sleep(0.01)
finally:
    s1.set(0); time.sleep(0.3); s1.off(); pi.stop()
```

> **Найди свои крайние точки.** SG90 разных партий упираются в разное. Начни с `travel=300` и увеличивай, пока качалка не начнёт «рычать» в крайнем положении — отступи на 50 мкс назад. Рычание = серва давит в упор и греется.
> **Задержка привода.** Контур у нас 200 Гц, а серва получает новый импульс только раз в 20 мс и поворачивается на 60° за ~0.1 с. Значит, самое медленное звено системы — механика. Это важно для Этапа 5: слишком «злой» PID будет раскачивать систему именно из-за этой задержки.

## Урок 29 — Миксер и проверка направлений

Собери вариант А: две сервы, к качалкам приклей бумажные «элероны» и «руль высоты» (или просто стрелки из скотча).

**Проверка направлений — ритуал перед каждым первым полётом у авиамоделистов:**

1. **MANUAL:** стик вправо → правый элерон вверх, левый вниз (у нас: качалка серво 1 в сторону «вправо»). Стик на себя → руль высоты вверх.
2. **STABILIZE:** наклони макет вправо (правое крыло вниз) → элероны должны работать на **возврат**: правый вниз, левый вверх. Нос вниз → руль высоты вверх.
3. Если стик правильно, а стабилизация наоборот — неправильный знак в IMU/фильтре. Если стик неправильно — `reverse=True` у сервы.

Для крыла (`airframe="wing"`) проверь то же самое: на крен элевоны расходятся в разные стороны, на тангаж — двигаются вместе.

---

# Этап 5. PID: замкнутый контур (1–2 недели)

Цель:

> Платформа (вариант Б) держит горизонт, когда наклоняешь основание, — без раскачки и без остаточной ошибки. Ты подобрал коэффициенты сам и видишь на графике, почему именно такие.

## Урок 30 — PID для полётного контроллера

```
ошибка = цель − измерено

P = Kp · ошибка                     «чем сильнее отклонились, тем сильнее исправляем»
I = Ki · ∫ошибка dt                 «если долго не можем дожать — дожимаем сильнее»
D = −Kd · скорость_изменения        «не дай разогнаться — тормози заранее»
```

Три приёма, которые отличают PID полётного контроллера от учебного:

| Приём | Проблема без него | Решение |
|---|---|---|
| **D по измерению, а не по ошибке** | резко сдвинул стик → ошибка скачком → D даёт удар по приводам (derivative kick) | считаем D от скорости изменения угла, а её **уже меряет гироскоп** — готовая и чистая производная |
| **ФНЧ на D** | D усиливает шум | фильтр первого порядка ~20 Гц |
| **Anti-windup** | привод упёрся, интеграл копится, потом долгий перелёт | не интегрируем, пока выход в пределе и ошибка толкает туда же; плюс лимит на сам интеграл |

```python
# ~/skypi/skypi/pid.py
import math
from .outputs import clamp


class PID:
    def __init__(self, kp=0.0, ki=0.0, kd=0.0, out_limit=1.0, i_limit=0.5, d_cutoff_hz=20.0):
        self.kp, self.ki, self.kd = kp, ki, kd
        self.out_limit, self.i_limit, self.d_cutoff = out_limit, i_limit, d_cutoff_hz
        self.reset()

    def set_gains(self, kp, ki, kd):
        self.kp, self.ki, self.kd = kp, ki, kd

    def reset(self):
        self.i = 0.0
        self.d = 0.0
        self.prev = None
        self.last_terms = (0.0, 0.0, 0.0)

    def update(self, target, measured, dt, rate=None):
        """rate — скорость изменения measured (для углов — гироскоп). Нет — считаем разностью."""
        err = target - measured
        p = self.kp * err

        if rate is None:
            rate = 0.0 if self.prev is None else (measured - self.prev) / dt
        self.prev = measured
        a = dt / (dt + 1.0 / (2 * math.pi * self.d_cutoff))
        self.d += a * (-self.kd * rate - self.d)

        unsat = p + self.i + self.d
        if abs(unsat) < self.out_limit or err * unsat < 0:          # anti-windup
            self.i = clamp(self.i + self.ki * err * dt, -self.i_limit, self.i_limit)

        self.last_terms = (p, self.i, self.d)
        return clamp(p + self.i + self.d, -self.out_limit, self.out_limit)
```

## Урок 31 — Платформа: сначала только P

Вариант Б, одна ось (серво 1 на GPIO 18, IMU на площадке).

```python
# ~/skypi/l31_platform.py
import sys, pigpio, csv, time, os, gc
from skypi.drivers.mpu6050 import MPU6050
from skypi.estimator import Attitude
from skypi.pid import PID
from skypi.outputs import Servo
from skypi.loop import RateLoop

KP, KI, KD = (float(x) for x in sys.argv[1:4])      # python -m ... 0.03 0 0
REVERSE = False                                       # если площадка «убегает» от горизонта — True

pi = pigpio.pi()
servo = Servo(pi, 18, reverse=REVERSE)
servo.set(0)
imu, att = MPU6050(), Attitude()
imu.calibrate_gyro()
pid = PID(KP, KI, KD, out_limit=1.0, i_limit=0.8)
loop = RateLoop(200)

name = f"platform_kp{KP}_ki{KI}_kd{KD}.csv"
try:
    os.sched_setaffinity(0, {3}); os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(50))
except PermissionError:
    print("без RT-приоритета (запусти через sudo)")
gc.freeze()

rows = []
t0 = time.perf_counter()
try:
    while time.perf_counter() - t0 < 30:
        dt = loop.wait()
        ax, ay, az, gx, gy, gz, _ = imu.read()
        roll, _ = att.update(ax, ay, az, gx, gy, dt)
        out = pid.update(0.0, roll, dt, rate=gx)
        servo.set(out)
        p, i, d = pid.last_terms
        rows.append((time.perf_counter() - t0, roll, out, p, i, d, dt))   # на диск — только после цикла
finally:
    servo.set(0); time.sleep(0.3); servo.off()
    with open(name, "w", newline="") as f:
        w = csv.writer(f); w.writerow(["t", "roll", "out", "p", "i", "d", "dt"]); w.writerows(rows)
    print("лог:", name, "overruns:", loop.overruns)
```

```bash
cd ~/skypi
sudo /home/pi/venv/bin/python l31_platform.py 0.01 0 0
sudo /home/pi/venv/bin/python l31_platform.py 0.03 0 0
sudo /home/pi/venv/bin/python l31_platform.py 0.08 0 0
```

Во время каждого прогона: держи основание ровно 5 с → наклони на ~20° и держи 5 с → верни → качни резко.

**Что увидишь (и почему):**

| Kp | Поведение | Почему |
|---|---|---|
| 0.01 | площадка вяло следует, **остаётся наклонённой** на 15° | чтобы серва отклонилась на 20°, P нужна большая ошибка. Только-P всегда оставляет остаточную ошибку |
| 0.03 | остаточная ошибка меньше, быстрее | больше P — меньше нужная ошибка |
| 0.08+ | площадка **дрожит/качается** сама | задержка сервы + большое усиление = система перерегулирует |

Это главный урок теории управления, который ты сейчас увидел руками: **P не может одновременно убрать ошибку и не раскачаться.**

## Урок 32 — Добавляем D, потом I. Процедура настройки

Классическая процедура (у Betaflight и ArduPilot — вариации на ту же тему):

1. **P:** поднимай, пока не появятся колебания. Запомни это значение `Kp_max`, возьми **~50–60%** от него.
2. **D:** добавляй, пока резкий толчок не будет гаснуть за одно-два качания, без «жужжания» сервы. Жужжит — D слишком большой (усиливает шум).
3. **I:** добавляй, пока остаточный наклон не будет уходить за ~1 с. Слишком большой I = медленная «волна» туда-сюда после отпускания.
4. Повтори пункт 1 чуть выше — D позволяет поднять P.

```bash
sudo /home/pi/venv/bin/python l31_platform.py 0.04 0 0.002
sudo /home/pi/venv/bin/python l31_platform.py 0.04 0.03 0.002
```

**Анализ на ПК (для каждого лога):**

```python
import pandas as pd, matplotlib.pyplot as plt, sys
df = pd.read_csv(sys.argv[1])
fig, ax = plt.subplots(3, 1, sharex=True, figsize=(12, 8))
df.plot(x="t", y="roll", ax=ax[0], grid=True, title="угол площадки (цель 0)")
df.plot(x="t", y=["p", "i", "d", "out"], ax=ax[1], grid=True, title="составляющие PID")
(df["dt"] * 1000).plot(ax=ax[2], grid=True, title="dt, мс")
plt.tight_layout(); plt.show()
```

По графику `p/i/d` видно, **кто работает**: пока держишь наклон, `p` уменьшается, а `i` растёт и забирает на себя работу — это и есть «дожимание». Третий график — связь с Этапом 2: провалы `dt` совпадают с рывками?

**Проверка:** финальные коэффициенты: наклон 20° отрабатывается < 1 с, остаточная ошибка < 1°, после толчка ≤ 2 качаний. Запиши их — это дефолты для `config.py`.

> **Двухосевая платформа (pan-tilt кронштейн):** та же программа, второй PID по `pitch` с `rate=gy` на серво 2. Оси влияют друг на друга, если IMU приклеен не соосно — это станет видно на графиках.

### Три вещи, которые стоит вынести из этапа

1. **P — сила, D — тормоз, I — терпение.** И у каждого своя «цена»: колебания, шум, медленная волна.
2. **Гироскоп — лучший датчик для D.** Вот почему у FPV-дронов «rate PID» (по угловой скорости) — внутренний и самый быстрый контур.
3. **Настраивают по графикам, а не на глаз.** Blackbox с `p/i/d/out/dt` — обязательная часть любого FC, поэтому в Этапе 8 он станет постоянным.

---

# Этап 6. Пульт, арминг, режимы и failsafe (2 недели)

Цель:

> Контроллер ведёт себя как настоящий: пока не прошли проверки — не армится; режимы переключаются с пульта; при потере связи сам уходит в безопасное состояние.

## Урок 33 — Arduino как RC-приёмник (протокол с контрольной суммой)

Настоящие приёмники шлют полётнику кадры по UART (протоколы SBUS, CRSF, IBUS) — **с контрольной суммой**, потому что битый кадр = рывок рулей. Делаем свой.

**Схема на Arduino:**
- Потенциометр → **A0** — стик газа (throttle).
- Джойстик: VRx → **A1** (крен), VRy → **A2** (тангаж), SW → **D2** (кнопка режима), питание джойстика 5V/GND.
- Датчик напряжения (модуль 0–25 В) → **A3**, на его вход — батарея (например, 18650 или 9V) — это «бортовая батарея».

```cpp
// rc_receiver.ino — Arduino Uno, кадр каждые 20 мс (50 Гц)
// Формат: RC,<thr>,<x>,<y>,<sw>,<vbat>*<XOR в hex>   — как в NMEA у GPS
const unsigned long PERIOD = 20;

void setup() {
  Serial.begin(115200);
  pinMode(2, INPUT_PULLUP);
}

void loop() {
  static unsigned long t = 0;
  if (millis() - t < PERIOD) return;
  t += PERIOD;

  char buf[48];
  int n = snprintf(buf, sizeof(buf), "RC,%d,%d,%d,%d,%d",
                   analogRead(A0), analogRead(A1), analogRead(A2),
                   digitalRead(2) == LOW ? 1 : 0, analogRead(A3));
  uint8_t cs = 0;
  for (int i = 0; i < n; i++) cs ^= buf[i];

  Serial.print(buf);
  Serial.print('*');
  if (cs < 0x10) Serial.print('0');
  Serial.println(cs, HEX);
}
```

```python
# ~/skypi/skypi/rc.py
import threading, time
from dataclasses import dataclass
import serial


@dataclass
class RcFrame:
    throttle: float      # 0..1
    roll: float          # −1..1
    pitch: float         # −1..1
    sw: bool
    vbat: float          # вольты


def _stick(raw, center=512, deadband=0.05):
    v = (raw - center) / 512.0
    if abs(v) < deadband:
        return 0.0
    return max(-1.0, min(1.0, v))


def parse(line: bytes):
    try:
        text = line.decode("ascii").strip()
        body, cs = text.split("*")
        calc = 0
        for ch in body.encode():
            calc ^= ch
        if calc != int(cs, 16) or not body.startswith("RC,"):
            return None
        thr, x, y, sw, vb = (int(v) for v in body[3:].split(","))
    except (ValueError, UnicodeDecodeError):
        return None
    return RcFrame(throttle=thr / 1023, roll=_stick(x), pitch=-_stick(y),   # «от себя» = нос вниз
                   sw=bool(sw), vbat=vb * 5.0 / 1023 * 5.0)                 # модуль делит на 5


class RcLink(threading.Thread):
    def __init__(self, port):
        super().__init__(daemon=True, name="rc")
        self.port = port
        self.lock = threading.Lock()
        self.frame, self.last_rx = None, 0.0
        self.good = self.bad = 0

    def run(self):
        while True:
            try:
                with serial.Serial(self.port, 115200, timeout=0.2) as ser:
                    while True:
                        line = ser.readline()
                        if not line:
                            continue
                        f = parse(line)
                        with self.lock:
                            if f:
                                self.frame, self.last_rx = f, time.monotonic()
                                self.good += 1
                            else:
                                self.bad += 1
            except serial.SerialException:
                time.sleep(1.0)          # кабель выдернули — ждём и пробуем снова

    def get(self):
        """(кадр, возраст кадра в секундах)"""
        with self.lock:
            return self.frame, time.monotonic() - self.last_rx

    def link_quality(self):
        with self.lock:
            total = self.good + self.bad
            return 100.0 * self.good / total if total else 0.0
```

**Проверка** (в Python-консоли на Pi):

```python
from skypi.rc import RcLink; import time
rc = RcLink("/dev/ttyUSB0"); rc.start(); time.sleep(3)
for _ in range(20): print(rc.get(), f"LQ={rc.link_quality():.1f}%"); time.sleep(0.2)
```

Выдерни USB — возраст кадра начинает расти. Это и есть детектор потери связи.

> **Почему кадры шлёт Arduino, а не Pi читает АЦП сам?** Это архитектура «приёмник → полётник». Приятный бонус: даже если Linux подвис, Arduino продолжает честно слать кадры — а Pi, проснувшись, увидит, что кадры **старые**, и поймёт, что с ним что-то было.

## Урок 34 — Арминг: машина состояний и pre-arm проверки

«Армить» = разрешить моторам крутиться. Настоящий FC **отказывается** армиться, пока что-то не так, и объясняет почему. Это самая важная функция безопасности.

```
             удержание ARM 2с / команда QGC
             + все pre-arm проверки OK
  ┌──────────┐ ─────────────────────────────► ┌─────────┐
  │ DISARMED │                                │  ARMED  │
  └──────────┘ ◄───────────────────────────── └─────────┘
      ▲          клик ARM / QGC / failsafe       │    ▲
      │          истёк                           │    │ связь вернулась
      │                                  нет RC  ▼    │
      │                                 > 0.5 с ┌──────────┐
      └──────── через 5 с в failsafe ────────── │ FAILSAFE │
                                                └──────────┘
```

**Pre-arm проверки SkyPi:**

| Проверка | Почему |
|---|---|
| IMU читается без ошибок, гироскоп откалиброван | без ориентации стабилизации нет |
| RC-кадры свежие (< 0.5 с) | нельзя армиться без пульта |
| Газ < 5% | классика: армишься с поднятым газом — дрон прыгает в лицо |
| Наклон < 25° | не армимся «вверх ногами» |
| Контур успевает (мало overruns) | если Linux тормозит — летать нельзя |

**Индикация (как у настоящих FC):**

| Состояние | RGB | Бипер |
|---|---|---|
| DISARMED, всё ок | синий «дышит» | — |
| pre-arm не пройден | жёлтый | 3 коротких при попытке арма |
| ARMED | зелёный | 1 длинный |
| FAILSAFE | красный мигает | частые писки |

Реле при арме замыкается — это «силовое питание моторов» (как arming switch / safety switch у ArduPilot). При дизарме размыкается **в первую очередь**.

## Урок 35 — Режимы полёта

| Режим | Стики крена/тангажа | Газ | Аналог в ArduPilot |
|---|---|---|---|
| **MANUAL** | напрямую на рули | напрямую | MANUAL |
| **STABILIZE** | задают **угол** (до ±30°), PID его держит; стики отпущены → горизонт | напрямую | FBWA (самолёт) / STABILIZE (коптер) |
| **ALT_HOLD** | как STABILIZE | стик в центре = **держать высоту**, выше/ниже = набор/снижение | ALT_HOLD |

Переключение — кликом кнопки джойстика (MANUAL → STABILIZE → ALT_HOLD → …).

**Высота — слияние барометра и сонара** (урок 14 + 13 базы): сонар точный, но видит только до ~1.5 м и только над ровной поверхностью; барометр работает везде, но шумит и дрейфует с погодой. Пока сонар валиден, баро медленно «подстраивается» под него; пропал сонар — летим по баро с последней поправкой. Так делают все дроны с лидаром для посадки.

```python
# ~/skypi/skypi/altitude.py
import threading, time
from smbus2 import SMBus
from bmp280 import BMP280
from gpiozero import DistanceSensor


class AltitudeWorker(threading.Thread):
    """25 Гц: баро + сонар → высота (м) и вертикальная скорость (м/с)."""

    def __init__(self, bus, addr, trig, echo):
        super().__init__(daemon=True, name="altitude")
        self.bmp = BMP280(i2c_dev=SMBus(bus), i2c_addr=addr)
        self.sonar = DistanceSensor(echo=echo, trigger=trig, max_distance=2.0, queue_len=3)
        self.lock = threading.Lock()
        self.alt = self.vz = 0.0
        self.sonar_ok = False
        self._zero = True

    def zero(self):
        """Вызывается при арме: «здесь высота 0» по барометру."""
        self._zero = True

    def run(self):
        base_p, offset, last = None, 0.0, time.monotonic()
        while True:
            p = self.bmp.get_pressure()
            if self._zero or base_p is None:
                base_p, offset, self._zero = p, 0.0, False
            baro = 44330.0 * (1.0 - (p / base_p) ** (1 / 5.255))      # барометрическая формула

            s = self.sonar.distance                                     # нет эха → max_distance
            sonar_ok = 0.03 < s < 1.5
            if sonar_ok:
                offset += 0.05 * ((s - baro) - offset)                  # баро подтягиваем к сонару
            meas = s if sonar_ok else baro + offset

            now = time.monotonic()
            dt, last = max(now - last, 1e-3), now
            with self.lock:
                new_alt = 0.7 * self.alt + 0.3 * meas
                self.vz = 0.8 * self.vz + 0.2 * (new_alt - self.alt) / dt
                self.alt, self.sonar_ok = new_alt, sonar_ok
            time.sleep(0.04)

    def get(self):
        with self.lock:
            return self.alt, self.vz, self.sonar_ok
```

> **Честно про ALT_HOLD на столе.** «Мотор» (яркость LED) не поднимает стенд, поэтому контур высоты не замкнут: ты сам поднимаешь стенд рукой, а контроллер реагирует — поднял выше цели → газ падает, опустил → газ растёт. Это демонстрация логики регулятора. Замкнётся она только на настоящем аппарате.
> **I2C из двух потоков.** MPU6050 читает главный поток, BMP280 — этот. Каждое чтение — одна атомарная транзакция ядра, так что данные не перемешаются, но чтение баро может задержать чтение IMU на ~0.5 мс. Увидишь это в blackbox по `dt`.

## Урок 36 — Failsafe: сценарии, которые надо проверить руками

| Сценарий | Ожидаемое поведение |
|---|---|
| Выдернул USB Arduino в ARMED | через 0.5 с: FAILSAFE, красный, писк, рули в горизонт (STABILIZE с нулевыми стиками), газ = `FS_THR`; через 5 с — DISARMED, реле разомкнулось |
| Вставил обратно до 5 с | выход из FAILSAFE, режим STABILIZE (не тот, что был — пилот выбирает заново) |
| Пытаешься армиться с газом > 5% | отказ, жёлтый, 3 писка, в QGC сообщение «PreArm: throttle not low» |
| Армишься, держа стенд под 40° | отказ «PreArm: not level» |
| `sudo kill -STOP <pid>` на 3 с, потом `kill -CONT` (заморозка процесса) | после разморозки кадры RC «старые» → кратковременный FAILSAFE; в Этапе 8 systemd-watchdog будет **перезапускать** зависший контроллер |

Все сценарии пройдены — только тогда Этап 6 закрыт. У настоящих пилотов failsafe проверяется **до** первого полёта, а не после первой потери.

---

# Этап 7. MAVLink и QGroundControl (1 неделя)

Цель:

> Подключить SkyPi к **QGroundControl** — той же наземной станции, что используют с ArduPilot и PX4. Увидеть свой авиагоризонт, армить с ноутбука и тюнить PID параметрами.

**MAVLink** — стандартный бинарный протокол дронов: сообщения `HEARTBEAT`, `ATTITUDE`, `SYS_STATUS`, команды, параметры. Если твой FC говорит на MAVLink — с ним работает вся экосистема (QGC, Mission Planner, MAVSDK, DroneKit).

## Урок 37 — Телеметрия: SkyPi появляется в QGC

1. На Windows установи **QGroundControl**. По умолчанию он слушает **UDP 14550** — ничего настраивать не нужно. Разреши его в брандмауэре Windows.
2. Узнай IP ПК (`ipconfig`) и пропиши в `config.py` → `GCS_ADDR`.

```python
# ~/skypi/skypi/mavlink_link.py
import threading, time
from pymavlink import mavutil

M = mavutil.mavlink


class MavLink(threading.Thread):
    def __init__(self, fc, gcs_addr):
        super().__init__(daemon=True, name="mavlink")
        self.fc = fc
        self.m = mavutil.mavlink_connection(f"udpout:{gcs_addr}", source_system=1, source_component=1)
        self.boot = time.monotonic()

    def ms(self):
        return int((time.monotonic() - self.boot) * 1000)

    def text(self, msg, severity=M.MAV_SEVERITY_INFO):
        self.m.mav.statustext_send(severity, msg.encode()[:50])

    def run(self):
        t_hb = t_att = t_slow = 0.0
        while True:
            now = time.monotonic()
            s = self.fc.snapshot()
            if now - t_att >= 0.05:                                  # 20 Гц
                t_att = now
                self.m.mav.attitude_send(self.ms(), s["roll_rad"], s["pitch_rad"], 0.0,
                                         s["gx_rad"], s["gy_rad"], 0.0)
            if now - t_hb >= 1.0:                                    # 1 Гц
                t_hb = now
                base = M.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED | M.MAV_MODE_FLAG_STABILIZE_ENABLED
                if s["armed"]:
                    base |= M.MAV_MODE_FLAG_SAFETY_ARMED
                state = M.MAV_STATE_CRITICAL if s["failsafe"] else (
                        M.MAV_STATE_ACTIVE if s["armed"] else M.MAV_STATE_STANDBY)
                self.m.mav.heartbeat_send(M.MAV_TYPE_FIXED_WING, M.MAV_AUTOPILOT_GENERIC,
                                          base, s["mode_id"], state)
            if now - t_slow >= 0.5:                                  # 2 Гц
                t_slow = now
                self.m.mav.vfr_hud_send(0.0, 0.0, 0, int(s["throttle"] * 100), s["alt"], s["vz"])
                self.m.mav.sys_status_send(0, 0, 0, int(s["load"] * 10), int(s["vbat"] * 1000),
                                           -1, -1, 0, 0, 0, 0, 0, 0)
                for msg in self.fc.pop_messages():                   # сообщения от FC пилоту
                    self.text(msg)
            self.handle_incoming()
            time.sleep(0.01)

    def handle_incoming(self):
        while (msg := self.m.recv_match(blocking=False)) is not None:
            t = msg.get_type()
            if t == "COMMAND_LONG" and msg.command == M.MAV_CMD_COMPONENT_ARM_DISARM:
                arm = msg.param1 > 0.5
                problems = self.fc.snapshot()["prearm"] if arm else []
                if problems:
                    self.m.mav.command_ack_send(msg.command, M.MAV_RESULT_DENIED)
                    self.text(f"PreArm: {problems[0]}", M.MAV_SEVERITY_CRITICAL)
                else:
                    self.fc.request_arm(arm)
                    self.m.mav.command_ack_send(msg.command, M.MAV_RESULT_ACCEPTED)
            elif t == "PARAM_REQUEST_LIST":
                self.send_all_params()
            elif t == "PARAM_REQUEST_READ":
                self.send_param(msg.param_id if msg.param_index < 0 else None, msg.param_index)
            elif t == "PARAM_SET":
                if self.fc.params.set(msg.param_id, msg.param_value):
                    self.send_param(msg.param_id)

    def send_param(self, name=None, index=-1):
        names = self.fc.params.names()
        if name is None:
            if not 0 <= index < len(names):
                return
            name = names[index]
        if name not in names:
            return
        self.m.mav.param_value_send(name.encode(), float(self.fc.params.get(name)),
                                    M.MAV_PARAM_TYPE_REAL32, len(names), names.index(name))

    def send_all_params(self):
        for i, _ in enumerate(self.fc.params.names()):
            self.send_param(index=i)
            time.sleep(0.005)
```

**Проверка:** запусти FC (Урок 39), открой QGroundControl → вверху появляется аппарат, **авиагоризонт наклоняется вместе со стендом**. В верхней панели — «Disarmed», клик по нему → Arm. Не прошли pre-arm — QGC покажет красное сообщение с причиной.

## Урок 38 — Параметры: тюнинг PID из QGroundControl

Параметры с сохранением на диск — это «EEPROM» полётного контроллера. В QGC: **Vehicle Setup → Parameters**. Меняешь `ROLL_KP` — он сразу применяется и сохраняется в `params.json`.

```python
# ~/skypi/skypi/params.py
import json, os, threading


class Params:
    def __init__(self, defaults, path):
        self.path, self.lock = path, threading.Lock()
        self.values = dict(defaults)
        if os.path.exists(path):
            with open(path) as f:
                saved = json.load(f)
            self.values.update({k: v for k, v in saved.items() if k in defaults})

    def names(self):
        return list(self.values)                       # порядок стабилен — это индексы для MAVLink

    def get(self, name):
        return self.values[name]

    def set(self, name, value):
        if name not in self.values:
            return False
        with self.lock:
            self.values[name] = float(value)
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.values, f, indent=1)
            os.replace(tmp, self.path)                 # атомарно: выключение питания не испортит файл
        return True
```

> Имя параметра в MAVLink — максимум **16 символов**. Поэтому `ROLL_KP`, а не `STABILIZE_ROLL_PROPORTIONAL`.
> Запись на SD — из потока MAVLink, не из контура. Контур только читает `params.get()`.

---

# Этап 8. Собираем полётный контроллер и делаем его живучим (1–2 недели)

## Урок 39 — `main.py`: всё вместе

```python
# ~/skypi/skypi/config.py
LOOP_HZ = 200
AIRFRAME = "plane"                 # "plane" | "wing"
I2C_BUS, MPU_ADDR, BMP_ADDR = 1, 0x68, 0x76
SERVO1_PIN, SERVO2_PIN = 18, 19
SERVO1_REVERSE, SERVO2_REVERSE = False, False
SONAR_TRIG, SONAR_ECHO = 14, 15
ARM_BUTTON, BEEPER, MOTOR_LED, MOTOR_RELAY, ERROR_LED = 16, 23, 22, 20, 17
RGB = (5, 6, 26)
RC_PORT = "/dev/ttyUSB0"
GCS_ADDR = "192.168.1.50:14550"    # IP ПК с QGroundControl
PARAMS_PATH = "/home/pi/skypi/params.json"
LOG_DIR = "/home/pi/skypi/logs"

MODES = ["MANUAL", "STABILIZE", "ALT_HOLD"]
RC_TIMEOUT = 0.5
FAILSAFE_DISARM_AFTER = 5.0

DEFAULT_PARAMS = {                 # подставь свои значения из Урока 32
    "ROLL_KP": 0.04, "ROLL_KI": 0.03, "ROLL_KD": 0.002,
    "PITCH_KP": 0.04, "PITCH_KI": 0.03, "PITCH_KD": 0.002,
    "ALT_KP": 0.5, "ALT_KI": 0.1, "ALT_KD": 0.2,
    "MAX_ANGLE": 30.0, "HOVER_THR": 0.5, "FS_THR": 0.3,
    "PREARM_MAX_TILT": 25.0,
}
```

```python
# ~/skypi/skypi/blackbox.py
import csv, os, queue, threading, time


class Blackbox(threading.Thread):
    FIELDS = ["t", "dt", "armed", "mode", "roll", "pitch", "t_roll", "t_pitch",
              "p", "i", "d", "out1", "out2", "thr", "alt", "alt_t", "rc_age"]

    def __init__(self, log_dir):
        super().__init__(daemon=True, name="blackbox")
        os.makedirs(log_dir, exist_ok=True)
        self.path = os.path.join(log_dir, time.strftime("skypi_%Y%m%d_%H%M%S.csv"))
        self.q = queue.Queue(maxsize=5000)
        self.dropped = 0

    def log(self, row):
        try:
            self.q.put_nowait(row)          # контур никогда не ждёт диск
        except queue.Full:
            self.dropped += 1

    def run(self):
        with open(self.path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(self.FIELDS)
            last_flush = time.monotonic()
            while True:
                w.writerow(self.q.get())
                if time.monotonic() - last_flush > 1.0:
                    f.flush()
                    last_flush = time.monotonic()
```

```python
# ~/skypi/skypi/main.py
import gc, math, os, queue, threading, time
import pigpio
from gpiozero import Device, Button, Buzzer, PWMLED, RGBLED, OutputDevice, LED
from gpiozero.pins.pigpio import PiGPIOFactory

from . import config as C
from .loop import RateLoop
from .drivers.mpu6050 import MPU6050
from .estimator import Attitude
from .pid import PID
from .outputs import Servo, mix, clamp
from .rc import RcLink
from .altitude import AltitudeWorker
from .blackbox import Blackbox
from .params import Params
from .mavlink_link import MavLink

try:
    from systemd import daemon as sd
except ImportError:
    sd = None

Device.pin_factory = PiGPIOFactory()


class FlightController:
    def __init__(self):
        self.params = Params(C.DEFAULT_PARAMS, C.PARAMS_PATH)
        self.pi = pigpio.pi()
        if not self.pi.connected:
            raise SystemExit("pigpiod не запущен")
        self.s1 = Servo(self.pi, C.SERVO1_PIN, reverse=C.SERVO1_REVERSE)
        self.s2 = Servo(self.pi, C.SERVO2_PIN, reverse=C.SERVO2_REVERSE)
        self.motor = PWMLED(C.MOTOR_LED)
        self.relay = OutputDevice(C.MOTOR_RELAY, active_high=False, initial_value=False)
        self.beeper, self.rgb, self.err_led = Buzzer(C.BEEPER), RGBLED(*C.RGB), LED(C.ERROR_LED)

        self.imu, self.att = MPU6050(C.I2C_BUS, C.MPU_ADDR), Attitude()
        self.pid_r, self.pid_p = PID(i_limit=0.5), PID(i_limit=0.5)
        self.pid_alt = PID(out_limit=0.5, i_limit=0.3, d_cutoff_hz=5)
        self.rc = RcLink(C.RC_PORT)
        self.alt = AltitudeWorker(C.I2C_BUS, C.BMP_ADDR, C.SONAR_TRIG, C.SONAR_ECHO)
        self.bb = Blackbox(C.LOG_DIR)
        self.mav = MavLink(self, C.GCS_ADDR)

        self.armed = self.failsafe = False
        self.fs_since = 0.0
        self.mode = "STABILIZE"
        self.alt_target = 0.0
        self.last_sw = False
        self.imu_errors = 0
        self.requests = queue.Queue()        # арм/дизарм из других потоков → обрабатывает только контур
        self.messages = queue.Queue()        # текст для пилота → уходит в QGC
        self.snap_lock = threading.Lock()
        self._snap = {"prearm": ["starting"], "armed": False, "failsafe": False}
        self.loop = None

        self._held = False
        self.btn = Button(C.ARM_BUTTON, bounce_time=0.05, hold_time=2)
        self.btn.when_held = self._on_hold
        self.btn.when_released = self._on_release
        self.set_status("disarmed")

    # ---------- взаимодействие с другими потоками ----------
    def _on_hold(self):
        self._held = True
        self.request_arm(True)

    def _on_release(self):
        if self._held:
            self._held = False
        elif self.armed:
            self.request_arm(False)         # короткий клик в ARMED = дизарм

    def request_arm(self, arm):
        self.requests.put(arm)

    def say(self, text):
        print("[fc]", text)
        self.messages.put(text)

    def pop_messages(self):
        out = []
        while not self.messages.empty():
            out.append(self.messages.get_nowait())
        return out

    def snapshot(self):
        with self.snap_lock:
            return dict(self._snap)

    # ---------- индикация ----------
    def set_status(self, st):
        if st == "disarmed":
            self.rgb.pulse(1, 1, on_color=(0, 0, 1))
        elif st == "armed":
            self.rgb.color = (0, 1, 0)
        elif st == "failsafe":
            self.rgb.blink(0.1, 0.1, on_color=(1, 0, 0))
        elif st == "denied":
            self.rgb.color = (1, 1, 0)

    # ---------- арминг ----------
    def prearm_problems(self, roll, pitch, frame, link_ok):
        p = []
        if self.imu_errors:
            p.append("IMU errors")
        if not link_ok:
            p.append("no RC")
        elif frame.throttle > 0.05:
            p.append("throttle not low")
        tilt = self.params.get("PREARM_MAX_TILT")
        if abs(roll) > tilt or abs(pitch) > tilt:
            p.append("not level")
        if self.loop and self.loop.overruns > 50:
            p.append("loop overruns")
        return p

    def arm(self, problems):
        if problems:
            self.say("PreArm: " + ", ".join(problems))
            self.set_status("denied")
            self.beeper.beep(0.05, 0.08, n=3)
            return
        self.armed, self.failsafe = True, False
        for pid in (self.pid_r, self.pid_p, self.pid_alt):
            pid.reset()
        self.alt.zero()
        self.alt_target = 0.0
        self.relay.on()
        self.set_status("armed")
        self.beeper.beep(0.6, 0.1, n=1)
        self.say(f"Armed, mode {self.mode}")

    def disarm(self, reason):
        self.relay.off()                    # силовое питание — первым делом
        self.armed = self.failsafe = False
        self.motor.value = 0
        self.set_status("disarmed")
        self.beeper.beep(0.1, 0.1, n=2)
        self.say(f"Disarmed: {reason}")

    # ---------- одна итерация контура ----------
    def step(self, dt):
        P = self.params
        now = time.monotonic()
        try:
            ax, ay, az, gx, gy, gz, _ = self.imu.read()
            self.imu_errors = max(0, self.imu_errors - 1)
        except OSError:
            self.imu_errors += 10
            self.err_led.on()
            if self.armed and self.imu_errors > 100:
                self.disarm("IMU lost")
            return
        self.err_led.off()
        roll, pitch = self.att.update(ax, ay, az, gx, gy, dt)

        frame, age = self.rc.get()
        link_ok = frame is not None and age < C.RC_TIMEOUT
        problems = self.prearm_problems(roll, pitch, frame, link_ok)

        while not self.requests.empty():
            want = self.requests.get_nowait()
            if want and not self.armed:
                self.arm(problems)
            elif not want and self.armed:
                self.disarm("pilot")

        # переключение режима кнопкой джойстика (по фронту)
        sw = bool(link_ok and frame.sw)
        if sw and not self.last_sw:
            self.mode = C.MODES[(C.MODES.index(self.mode) + 1) % len(C.MODES)]
            if self.mode == "ALT_HOLD":
                self.alt_target = self.alt.get()[0]
                self.pid_alt.reset()
            self.beeper.beep(0.03, 0.05, n=C.MODES.index(self.mode) + 1)
            self.say(f"Mode {self.mode}")
        self.last_sw = sw

        # failsafe
        if self.armed and not link_ok:
            if not self.failsafe:
                self.failsafe, self.fs_since = True, now
                self.set_status("failsafe")
                self.beeper.beep(0.05, 0.05, n=None)          # пищим, пока не выйдем
                self.say("FAILSAFE: RC lost")
            elif now - self.fs_since > C.FAILSAFE_DISARM_AFTER:
                self.beeper.off()
                self.disarm("failsafe timeout")
        elif self.failsafe and link_ok:
            self.failsafe = False
            self.beeper.off()
            self.mode = "STABILIZE"
            self.set_status("armed")
            self.say("RC regained, STABILIZE")

        # входы пилота (в failsafe — «руки прочь»)
        if link_ok and not self.failsafe:
            s_roll, s_pitch, thr = frame.roll, frame.pitch, frame.throttle
        else:
            s_roll = s_pitch = 0.0
            thr = P.get("FS_THR")
        mode = "STABILIZE" if self.failsafe else self.mode

        t_roll = t_pitch = 0.0
        alt, vz, _ = self.alt.get()
        if not self.armed:
            out1 = out2 = throttle = 0.0
        else:
            if mode == "MANUAL":
                r_out, p_out = s_roll, s_pitch
            else:
                self.pid_r.set_gains(P.get("ROLL_KP"), P.get("ROLL_KI"), P.get("ROLL_KD"))
                self.pid_p.set_gains(P.get("PITCH_KP"), P.get("PITCH_KI"), P.get("PITCH_KD"))
                t_roll, t_pitch = s_roll * P.get("MAX_ANGLE"), s_pitch * P.get("MAX_ANGLE")
                r_out = self.pid_r.update(t_roll, roll, dt, rate=gx)
                p_out = self.pid_p.update(t_pitch, pitch, dt, rate=gy)

            if mode == "ALT_HOLD":
                climb = (thr - 0.5) * 2                        # стик газа: центр = держать
                if abs(climb) < 0.1:
                    climb = 0.0
                self.alt_target += climb * 0.5 * dt            # до 0.5 м/с
                self.pid_alt.set_gains(P.get("ALT_KP"), P.get("ALT_KI"), P.get("ALT_KD"))
                throttle = P.get("HOVER_THR") + self.pid_alt.update(self.alt_target, alt, dt, rate=vz)
            else:
                throttle = thr
            throttle = clamp(throttle, 0.0, 1.0)
            out1, out2 = mix(C.AIRFRAME, r_out, p_out)

        self.s1.set(out1)
        self.s2.set(out2)
        self.motor.value = throttle

        p_, i_, d_ = self.pid_r.last_terms
        self.bb.log((round(now, 4), round(dt * 1000, 2), int(self.armed), mode, round(roll, 2),
                     round(pitch, 2), round(t_roll, 1), round(t_pitch, 1), round(p_, 4), round(i_, 4),
                     round(d_, 4), round(out1, 3), round(out2, 3), round(throttle, 3),
                     round(alt, 2), round(self.alt_target, 2), round(age, 3)))
        with self.snap_lock:
            self._snap = {
                "roll_rad": math.radians(roll), "pitch_rad": math.radians(pitch),
                "gx_rad": math.radians(gx), "gy_rad": math.radians(gy),
                "armed": self.armed, "failsafe": self.failsafe, "mode": mode,
                "mode_id": C.MODES.index(mode), "throttle": throttle, "alt": alt, "vz": vz,
                "vbat": frame.vbat if frame else 0.0, "prearm": problems,
                "load": min(100.0, dt / self.loop.period * 100) if self.loop else 0.0,
            }

    # ---------- запуск ----------
    def run(self):
        os.sched_setaffinity(0, {0, 1, 2})         # фоновые потоки унаследуют ядра 0–2
        for t in (self.rc, self.alt, self.bb, self.mav):
            t.start()

        self.say("Calibrating gyro, keep still")
        self.beeper.beep(0.05, 0.2, n=3, background=False)
        self.imu.calibrate_gyro()

        try:
            os.sched_setaffinity(0, {3})
            os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(50))
        except PermissionError:
            self.say("WARN: no RT priority (run as root/systemd)")
        gc.collect()
        gc.freeze()

        self.loop = RateLoop(C.LOOP_HZ)
        if sd:
            sd.notify("READY=1")
        self.say("SkyPi ready")
        last_wd = 0.0
        try:
            while True:
                dt = self.loop.wait()
                self.step(min(dt, 0.05))           # после паузы не даём dt взорвать интеграторы
                if sd and time.monotonic() - last_wd > 0.5:
                    sd.notify("WATCHDOG=1")
                    last_wd = time.monotonic()
        finally:
            self.relay.off()
            self.s1.set(0); self.s2.set(0)
            time.sleep(0.2)
            self.s1.off(); self.s2.off()
            self.pi.stop()


if __name__ == "__main__":
    FlightController().run()
```

```bash
cd ~/skypi && sudo /home/pi/venv/bin/python -m skypi.main
```

**Проверка:** пройди **все** сценарии из Урока 36 и Урока 29 на собранном FC. Параллельно в QGC — горизонт, режим, сообщения, арм с ноутбука.

> **Архитектура одной фразой:** один поток владеет состоянием (контур), остальные потоки только **поставляют данные** (RC, высота) или **забирают снимок** (MAVLink, blackbox). Запросы извне (кнопка, QGC) — через очередь, чтобы арм/дизарм менял только контур. Это тот же паттерн, что в капстоуне базового уровня, но теперь осознанно: **single writer**.

## Урок 40 — systemd с RT-настройками и watchdog

```ini
# /etc/systemd/system/skypi.service
[Unit]
Description=SkyPi flight controller
After=pigpiod.service network-online.target
Requires=pigpiod.service

[Service]
Type=notify
WorkingDirectory=/home/pi/skypi
ExecStartPre=/bin/sh -c 'echo performance | tee /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor'
ExecStart=/home/pi/venv/bin/python -m skypi.main
Environment=PYTHONUNBUFFERED=1
WatchdogSec=2
Restart=always
RestartSec=1
TimeoutStartSec=30

[Install]
WantedBy=multi-user.target
```

> Сервис работает от root, потому что ему нужны `SCHED_FIFO` и сервисный доступ к `/sys`. Для учебного стенда это приемлемо; «по-взрослому» — отдельный пользователь с `AmbientCapabilities=CAP_SYS_NICE`.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now skypi
journalctl -u skypi -f
```

**Что даёт `WatchdogSec=2`:** если контур не прислал `WATCHDOG=1` 2 секунды (завис, deadlock, бесконечный цикл), systemd **убивает и перезапускает** процесс. Проверь:

```bash
sudo kill -STOP $(systemctl show -p MainPID --value skypi)   # «заморозить» контроллер
# через 2 с в журнале: Watchdog timeout → killing → restart
```

**Аппаратный watchdog — последняя линия обороны.** Если зависнет весь Linux, никакой systemd не поможет. В SoC Pi есть аппаратный таймер:

```bash
# /boot/firmware/config.txt
dtparam=watchdog=on
# /etc/systemd/system.conf
RuntimeWatchdogSec=15
```

Теперь systemd «гладит» аппаратный таймер, и при зависании ядра Pi сама перезагрузится через 15 с.

> [!warning] Перезапуск в воздухе — не спасение
> У настоящего аппарата рестарт FC = падение. Поэтому на Linux-автопилотах рядом всегда стоит простой микроконтроллер, который при молчании Linux переключает рули на пульт напрямую (у Navio2 и Pixhawk — отдельный чип для этого). В нашем стенде эту роль мог бы играть Arduino — это хорошая идея для самостоятельного расширения.

## Урок 41 — Телеметрия в твою IoT-инфраструктуру (RabbitMQ → .NET → PostgreSQL)

У тебя уже есть конвейер из Этапа 2 [[ESP32 - продвинутый гайд]]: MQTT → RabbitMQ → .NET Worker → PostgreSQL. SkyPi — ещё один источник данных. Добавь в `main.py` поток-мост (1 Гц, чтобы не нагружать ни сеть, ни Pi):

```python
# ~/skypi/skypi/mqtt_bridge.py
import threading, time
import paho.mqtt.client as mqtt


class MqttBridge(threading.Thread):
    def __init__(self, fc, host, user, password):
        super().__init__(daemon=True, name="mqtt")
        self.fc = fc
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="skypi")
        self.c.username_pw_set(user, password)
        self.c.connect_async(host, 1883)
        self.c.loop_start()                  # переподключение paho делает сам

    def run(self):
        while True:
            s = self.fc.snapshot()
            for key in ("alt", "vbat", "throttle"):
                self.c.publish(f"sensors/skypi/{key}", round(s.get(key, 0.0), 3))
            self.c.publish("sensors/skypi/roll", round(s.get("roll_rad", 0.0) * 57.2958, 1))
            self.c.publish("sensors/skypi/armed", int(s.get("armed", False)))
            time.sleep(1)
```

В `FlightController.__init__`: `self.mqtt = MqttBridge(self, "192.168.1.50", "esp", "esp-pass")`, и добавь `self.mqtt` в список потоков в `run()`.

> RabbitMQ превращает MQTT-топик `sensors/skypi/alt` в routing key `sensors.skypi.alt` — ровно тот формат, что уже понимает твой .NET Worker. Проверь в MQTTX и в таблице `sensor_readings`.
> Чек-лист сети тот же, что для ESP32: IP ПК вместо localhost, пользователь `esp` в RabbitMQ, порт 1883 открыт в брандмауэре Windows.

**Проверка:** в PostgreSQL появляются строки `skypi` с высотой, напряжением батареи и фактом арма; история «полётов» сохраняется.

### Три вещи, которые стоит вынести из этапа

1. **Один писатель состояния.** Всё, что меняет арм/режим, идёт через одну точку. Большинство аварий в софте дронов — гонки между «кто-то дизармил» и «кто-то одновременно армил».
2. **Живучесть многослойна:** try/except в контуре → failsafe по RC → systemd watchdog → аппаратный watchdog. Каждый слой ловит то, что пропустил предыдущий.
3. **Бортовое ≠ наземное.** Контур не знает о MQTT и Postgres. Всё тяжёлое живёт в фоновых потоках, а лучше — на земле.

---

# Этап 9. .NET на Raspberry Pi (1 неделя)

Цель:

> Запустить C# на Pi для работы с железом и сравнить с Python на твоей же задаче.

.NET официально поддерживает **linux-arm** (32-битный ARMv7 — это и есть Pi 2). Для железа есть пакет **System.Device.Gpio** (GPIO, I2C, SPI, PWM) и **Iot.Device.Bindings** — готовые драйверы для сотен датчиков (BMP280, MPU6050, HC-SR04, LCD1602, DHT...).

## Урок 42 — IMU + фильтр + джиттер на C#

**На Windows** (SDK на Pi 2 не ставим — собирать там мучительно долго):

```powershell
dotnet new console -n SkyPi.Imu
cd SkyPi.Imu
dotnet add package System.Device.Gpio
```

```csharp
// Program.cs — тот же эксперимент, что Уроки 22 + 26, но на C#
using System.Buffers.Binary;
using System.Device.Gpio;
using System.Device.I2c;
using System.Diagnostics;

using var imu = I2cDevice.Create(new I2cConnectionSettings(busId: 1, deviceAddress: 0x68));
imu.Write(new byte[] { 0x6B, 0x01 });   // PWR_MGMT_1: проснуться
Thread.Sleep(100);
imu.Write(new byte[] { 0x1A, 0x03 });   // DLPF ~44 Гц
imu.Write(new byte[] { 0x1B, 0x08 });   // гироскоп ±500 °/с

using var gpio = new GpioController();
gpio.OpenPin(17, PinMode.Output);       // красный LED: горит при крене > 20°

var reg = new byte[] { 0x3B };
var buf = new byte[14];
var dts = new List<double>(4000);
var sw = Stopwatch.StartNew();
double period = 1.0 / 200, next = sw.Elapsed.TotalSeconds, last = next, roll = 0;

while (dts.Count < 4000)                // 20 секунд
{
    next += period;
    var wait = next - sw.Elapsed.TotalSeconds;
    if (wait > 0.002) Thread.Sleep(TimeSpan.FromSeconds(wait - 0.001));   // грубо спим
    while (sw.Elapsed.TotalSeconds < next) Thread.SpinWait(20);           // точно добиваем

    var now = sw.Elapsed.TotalSeconds;
    var dt = now - last;
    last = now;
    dts.Add(dt * 1000);

    imu.WriteRead(reg, buf);
    short ax = BinaryPrimitives.ReadInt16BigEndian(buf.AsSpan(0, 2));
    short ay = BinaryPrimitives.ReadInt16BigEndian(buf.AsSpan(2, 2));
    short az = BinaryPrimitives.ReadInt16BigEndian(buf.AsSpan(4, 2));
    short gx = BinaryPrimitives.ReadInt16BigEndian(buf.AsSpan(8, 2));

    double accRoll = Math.Atan2(ay, az) * 180 / Math.PI;
    roll = 0.98 * (roll + gx / 65.5 * dt) + 0.02 * accRoll;
    gpio.Write(17, Math.Abs(roll) > 20 ? PinValue.High : PinValue.Low);
}

dts.RemoveAt(0);
dts.Sort();
Console.WriteLine($"median {dts[dts.Count / 2]:F2} ms | p99 {dts[(int)(dts.Count * 0.99)]:F2} | max {dts[^1]:F2} | roll {roll:F1}°");
```

```powershell
dotnet publish -c Release -r linux-arm --self-contained true -p:PublishSingleFile=true -o out
scp -r out pi@skypi.local:~/imu-cs
```

```bash
chmod +x ~/imu-cs/SkyPi.Imu
~/imu-cs/SkyPi.Imu
sudo taskset -c 3 chrt -f 50 ~/imu-cs/SkyPi.Imu     # то же на изолированном ядре с RT-приоритетом
```

**Сравни с Python** в таблице Урока 22 — и подумай, почему:

| Что | Python | C# |
|---|---|---|
| Старт процесса | ~1 с | 1–3 с (self-contained, JIT) |
| CPU на итерацию | больше (интерпретатор) | меньше (JIT) |
| Паузы | GIL + GC Python | GC .NET (редкие, но бывают) |
| Точность ожидания | `sleep` | `Sleep` + `SpinWait` — точнее, но **съедает ядро** (на изолированном ядре 3 — допустимо) |

> Если GC мешает — в `.csproj` добавь `<ServerGarbageCollector>false</ServerGarbageCollector>` и `<ConcurrentGarbageCollection>false</ConcurrentGarbageCollection>`, и главное — **не аллоцируй в цикле** (заметь: буферы `reg`/`buf` созданы один раз до цикла — это не случайность).
> Готовые драйверы: `dotnet add package Iot.Device.Bindings` → `Iot.Device.Bmxx80.Bmp280`, `Iot.Device.Imu.Mpu6050`, `Iot.Device.Hcsr04`. Для учёбы полезнее один раз написать на регистрах, для продакшена — брать биндинги.

## Урок 43 — Наземная станция на .NET

В плане ESP32 Этап 3 — «.NET Dashboard с pitch/roll в реальном времени». Он же теперь получает данные SkyPi из RabbitMQ (Урок 41). Минимум:

- ASP.NET Core + **SignalR**-хаб;
- `BackgroundService` подписан на RabbitMQ (`sensors.skypi.#`) и шлёт значения в хаб;
- страница рисует авиагоризонт (canvas: повёрнутая линия горизонта на `roll`, сдвинутая на `pitch`) и индикатор ARMED/DISARMED.

Это твоя территория — .NET-часть оставляю как самостоятельную, по схеме:

```
SkyPi (Python FC) ──MQTT──► RabbitMQ ──AMQP──► .NET BackgroundService ──SignalR──► браузер
                                                     └──► PostgreSQL (история)
```

---

# Капстоун: чеклист «SkyPi готов»

- [ ] Этап 2: цикл 200 Гц, p99 < 6 мс под нагрузкой; знаю, что делают `isolcpus`, `SCHED_FIFO`, `gc.freeze`
- [ ] Этап 3: комплементарный фильтр, график «акселерометр / гироскоп / фильтр» вклеен в заметку
- [ ] Этап 4: сервы через pigpio, найдены endpoints, миксеры `plane` и `wing` проверены по направлениям
- [ ] Этап 5: платформа держит горизонт, PID настроен по графикам blackbox, записал финальные коэффициенты
- [ ] Этап 6: RC-кадры с контрольной суммой, pre-arm проверки, 3 режима, все сценарии failsafe пройдены
- [ ] Этап 7: SkyPi в QGroundControl — горизонт, арм с ноутбука, тюнинг параметрами
- [ ] Этап 8: сервис с watchdog переживает `kill -STOP`, перезагрузку и выдёргивание Arduino; телеметрия в PostgreSQL
- [ ] Этап 9: тот же контур на C#, сравнение с Python записано

---

## Интересные факты

- **Вертолёт Ingenuity на Марсе** летал под Linux: основной полётный софт работал на процессоре Snapdragon 801 (как в смартфонах 2014 года), а микроконтроллеры и FPGA были прослойкой к датчикам/приводам и страховкой. Та же архитектура «Linux + микроконтроллер», что у SkyPi с Arduino.
- **ArduPilot на Raspberry Pi** — не хобби-проект, а официально поддерживаемая платформа (Navio2, раньше — PXFmini, BeagleBone Blue). Там ядро Linux с RT-патчем и контур 400 Гц на C++.
- **Почему у FPV-дронов 8 кГц, а у самолёта 50 Гц хватает?** Маленький квадрокоптер нестабилен сам по себе и реагирует за миллисекунды; самолёт аэродинамически устойчив, а его рули (серво) всё равно обновляются раз в 20 мс. Частоту контура выбирают под **самое быстрое** звено системы.
- **Комплементарный фильтр** на Apollo не стоял — там был фильтр Калмана, придуманный в 1960 году во многом под навигацию программы Apollo. Комплементарный фильтр — его «бедный родственник», которого хватает для крена/тангажа.
- **Pre-arm проверки** в ArduPilot появились после множества аварий «армился с кривой калибровкой»: сейчас их десятки, и отключать их — первое, что опытные пилоты запрещают новичкам.

## Чего в этом треке СОЗНАТЕЛЬНО нет

- **Пропеллеров и настоящих моторов (ESC, бесколлекторные).** Это опасно (травмы, литиевые батареи) и требует нормального FC. Всё, что ты сделал, переносится на реальный аппарат — но полёт делается на готовом полётнике.
- **GPS, навигации по точкам, миссий.** Это следующий уровень (EKF, Waypoints) — и там разумно брать готовый ArduPilot.
- **Рыскания (yaw).** Без магнитометра yaw по гироскопу уплывает; для стенда-самолёта он не нужен.
- **RT-ядра (PREEMPT_RT).** Можно собрать, и джиттер станет ещё меньше — но это отдельный проект сборки ядра.

## Что дальше: путь к настоящему БПЛА

```
SkyPi (понимаешь КАК это работает)
   ↓
Готовый полётный контроллер (SpeedyBee / Matek) + ArduPilot или INAV
   ↓
Raspberry Pi как COMPANION COMPUTER: подключается к FC по UART, говорит MAVLink
   (твой код из Этапа 7 почти без изменений → MAVSDK / pymavlink)
   ↓
Камера + компьютерное зрение на борту или на земле (Этап 8 ESP32-плана, .NET + AI)
```

Pi 2 для роли companion computer слабоват (нет Wi-Fi, 1 ГБ), но **весь код и понимание переносятся** на Pi 4/5 или Pi Zero 2 W один в один.

---

## Частые проблемы

| Симптом | Причина / решение |
|---|---|
| Угол «плывёт» при каждом наклоне | знак `gx`/`gy` не совпадает со знаком угла по акселерометру (Урок 26) |
| Угол дрожит при работающих сервах | вибрации/помехи: ФНЧ `CONFIG=0x03`, IMU подальше от серв, конденсатор в питание серв |
| Платформа раскачивается сама | Kp слишком большой или D=0; при «жужжании» — наоборот, D слишком большой |
| Площадка убегает от горизонта до упора | обратный знак: `reverse=True` у сервы |
| Серва дёргается хаотично | не запущен `pigpiod` / программный PWM вместо pigpio / нет общей земли / питание от Pi |
| Pi перезагружается при движении серв | сервы питаются от Pi — нужно отдельное 5V (см. «Питание стенда») |
| `OSError 121` на IMU посреди работы | просадка питания, длинные провода I2C на 400 кГц — укороти или верни 100 кГц |
| `PermissionError` на `sched_setscheduler` | нужен root: `sudo .../python` или systemd-сервис |
| Большой джиттер, хотя ядро изолировано | проверь `cat /sys/devices/system/cpu/isolated` (должно быть `3`), governor `performance`, не пишет ли контур на диск |
| FAILSAFE сам по себе в работе | RC-кадры не доходят: `link_quality()` < 95% — проверь кабель USB, скорость 115200 |
| QGC не видит аппарат | неверный `GCS_ADDR`, брандмауэр Windows блокирует UDP 14550, Pi и ПК в разных подсетях |
| QGC видит, но параметры не грузятся | ответы на `PARAM_REQUEST_LIST` уходят слишком быстро — увеличь паузу в `send_all_params` |
| systemd убивает сервис при старте | калибровка гироскопа дольше `TimeoutStartSec`/`WatchdogSec`: `READY=1` отправляется только после неё — не трогай стенд при старте |
| C#: `Unable to load libSystem.Native` / не запускается | собрано под `linux-arm64` вместо `linux-arm`, или забыл `chmod +x` |
