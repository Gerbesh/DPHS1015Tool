# DPHS1015Tool

Монитор заряда гарнитуры Dark Project DP-HS-1015 для Windows. Показывает заряд в окне и числом в трее, работает и через USB-донгл 2.4G, и через Bluetooth.

[English below](#english)

![Окно программы](docs/screenshot.png)

## Что умеет

- Показывает заряд, тип связи и время последнего замера.
- Считает расход и сколько осталось до разряда.
- Рисует историю заряда за час, 12 часов, сутки или три дня.
- Предупреждает на 20, 10 и 5 %.
- Сидит в трее и может запускаться вместе с Windows.

## Установка

1. Скачайте `DPHS1015Tool-…-win64.zip` со страницы [Releases](https://github.com/Gerbesh/DPHS1015Tool/releases/latest).
2. Распакуйте в любую папку и запустите `DPHS1015Tool.exe`.

Python и драйверы ставить не нужно. Нужна 64-битная Windows; проверено на Windows 11. Программа не подписана, поэтому при первом запуске SmartScreen спросит подтверждение: «Подробнее» → «Выполнить в любом случае».

Гарнитура должна быть подключена через родной донгл (USB `10D6:B011`) или сопряжена с компьютером по Bluetooth. Окно закрывается в трей; открыть его снова можно щелчком по значку.

## Как читать показания

Под числом заряда написано, откуда оно взято.

- **Точно** — гарнитура только что сама сообщила заряд.
- **Оценка** — последний точный замер минус расход за прошедшее время.

Оценка нужна потому, что донгл не отвечает на запрос заряда, пока через него идёт звук. Достаточно, чтобы любая программа держала звуковой выход открытым, пусть даже в тишине. Через секунду-две после остановки звука донгл отвечает снова. Программа повторяет запрос каждые 20 секунд, так что точное значение появляется в первой же паузе.

Если программа держит выход открытым постоянно (так делают, например, игровые движки и некоторые плееры), точных замеров не будет весь сеанс. Это нормально: оценка считается по реальному расходу.

Остальное коротко:

- **Связь 2.4G** определяется по сообщениям донгла: он сам сообщает, когда гарнитура подключилась и когда пропала.
- **Bluetooth** — это значение, которое показывает Windows. Оно может запаздывать.
- **Расход** считается по замерам за последний час. Пока их мало, берётся обычный расход по истории за 90 дней.
- **Зарядка** определяется по росту заряда: отдельного признака гарнитура не передаёт.
- Показания гарнитуры плавают на 1–2 %.

## Где лежат данные

В `%LOCALAPPDATA%\DPHS1015Tool`: история замеров (`measurements.db`), состояние (`state.json`) и журнал (`diagnostics.log`, не больше 2 МБ плюс один предыдущий файл). Наружу программа ничего не отправляет.

## Сборка из исходников

Нужен 64-битный Python 3.12 с python.org.

~~~powershell
.\build.ps1
~~~

Скрипт создаёт окружение, ставит зависимости, прогоняет тесты и собирает `dist\DPHS1015Tool\` и zip-архив для релиза.

Запуск без сборки:

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r runtime-requirements.txt
.\.venv\Scripts\python.exe dphs1015tool.py
~~~

`probe_dongle.py` — отдельный скрипт для диагностики: он только слушает донгл и печатает, какие HID-интерфейсы видит.

## Лицензия

Лицензии у проекта нет.

---

## English

A battery monitor for the Dark Project DP-HS-1015 headset on Windows. It shows the charge in a window and as a number in the tray, over the 2.4G USB dongle or Bluetooth. The interface is in Russian.

### Install

1. Download `DPHS1015Tool-…-win64.zip` from [Releases](https://github.com/Gerbesh/DPHS1015Tool/releases/latest).
2. Unzip it anywhere and run `DPHS1015Tool.exe`.

No Python or drivers are needed. It needs 64-bit Windows and was tested on Windows 11. The program is unsigned, so SmartScreen asks once: "More info" → "Run anyway".

### Reading the numbers

The label under the charge says where it came from: **точно** is a value the headset has just reported, **оценка** is the last reported value minus the drain since then.

The estimate exists because the dongle does not answer the battery query while audio is playing through it. Any program holding the audio output open is enough, even when it plays silence. The dongle answers again a second or two after the audio stops. The app asks every 20 seconds, so the exact value shows up in the first pause.

- The 2.4G connection state comes from the dongle's own link reports.
- The Bluetooth value is the one Windows reports, and it can lag.
- The drain rate uses the last hour of readings, or the usual rate from 90 days of history until there are enough.
- Charging is inferred from a rising charge; the headset sends no charging flag.

### Data

Everything is stored in `%LOCALAPPDATA%\DPHS1015Tool`. Nothing is sent anywhere.

### Build

Install 64-bit Python 3.12 from python.org and run `.\build.ps1`. It creates the environment, runs the tests and builds `dist\DPHS1015Tool\` and the release zip.

### License

The project has no license.
