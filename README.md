# DPHS1015Tool

Windows battery monitor for the Dark Project DP-HS-1015 headset over 2.4 GHz USB and Bluetooth.

[English](#english) · [Русский](#русский) · [GitHub Releases](https://github.com/Gerbesh/DPHS1015Tool/releases)

## English

DPHS1015Tool shows the reported charge, connection mode, battery history and estimated discharge rate. It supports system tray operation, low-battery alerts and optional launch at sign-in. The interface is primarily in Russian.

### Download and run

1. Install 64-bit Python 3.12 from python.org with the Windows launcher enabled. The release was tested on Windows 11 x64 with .NET Framework 4.x.
2. Download **DPHS1015Tool.exe** from GitHub Releases. Keep it in a permanent folder if you enable launch at sign-in. The release EXE is an unsigned launcher. Set up its per-user Python environment once, with internet access.

   ~~~powershell
   Start-Process .\DPHS1015Tool.exe -ArgumentList '--setup' -Wait
   .\DPHS1015Tool.exe
   ~~~

3. Plug in the matching USB receiver (VID 10D6, PID B011) or pair one DP-HS-1015 with Windows. Start the headset in the mode you want to monitor. Double-click the tray icon to reopen the window.

The optional **DPHS1015Probe.exe** uses the same Python environment. It reads HID descriptors and summarizes incoming reports without sending commands.

~~~powershell
.\DPHS1015Probe.exe --seconds 10
~~~

If you download only the probe, run `.\DPHS1015Probe.exe --setup` first. Release hashes can be checked with `Get-FileHash -Algorithm SHA256 .\DPHS1015Tool.exe, .\DPHS1015Probe.exe` and compared with **SHA256SUMS.txt**.

### What the readings mean

- **2.4 GHz** reads the dongle's GetBattVal battery response on its vendor HID interface. The utility sends up to three read-only battery queries per poll and uses the middle valid reply (the higher of two when only two arrive). The headset must be reachable over 2.4 GHz. Replies can fluctuate by around 1–2 percentage points and can time out. The device-reported percentage is approximate.
- **Bluetooth** uses the battery property exposed by Windows for DP-HS-1015 Hands-Free AG. The value can lag or be unavailable. Bluetooth discovery uses the device name Windows reports. The app is intended for one headset of this model at a time.
- **Discharge rate** estimates percentage points per hour using at least eight device readings spanning 30–60 minutes. Rolling medians smooth the readings, changes of up to one percentage point are filtered, and a linear fit measures the remaining trend. A slow discharge can leave the estimate pending or retain the previous estimate. Charging is inferred from a sustained rise because the confirmed GetBattVal response has no charging flag. The UI may show an estimate between readings.
- **Local data** is stored under `%LOCALAPPDATA%\DPHS1015Tool`, including the SQLite measurement history and diagnostic log. Review local diagnostics for device details before sharing them.

### Build from source

Run these commands from the project directory in PowerShell. The .NET Framework compiler builds both release launchers and **SHA256SUMS.txt** into `dist\release`. The launchers embed project source and use Python dependencies installed locally during setup.

~~~powershell
.\build-release.ps1
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r runtime-requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -v
.\.venv\Scripts\python.exe dphs1015tool.py
~~~

For an optional local PyInstaller bundle with runtimes included, run `.\build.ps1` from an environment with Python 3.12 on PATH. It produces `dist\DPHS1015Tool\DPHS1015Tool.exe` (keep the directory together) and `dist\DPHS1015Probe.exe`.

### License

The project ships without a project license.

## Русский

DPHS1015Tool показывает уровень заряда, режим подключения, историю замеров и оценку расхода. Есть иконка в трее, предупреждения о низком заряде и автозапуск при входе в Windows. Интерфейс преимущественно на русском.

### Скачать и запустить

1. Установите 64-битный Python 3.12 с python.org и включите Windows launcher в установщике. Релиз проверен на Windows 11 x64 с .NET Framework 4.x.
2. Скачайте **DPHS1015Tool.exe** из GitHub Releases. Для автозапуска сохраните его в постоянной папке. EXE представляет собой запускатель без цифровой подписи. Один раз установите зависимости в окружение текущего пользователя. Для этого понадобится интернет.

   ~~~powershell
   Start-Process .\DPHS1015Tool.exe -ArgumentList '--setup' -Wait
   .\DPHS1015Tool.exe
   ~~~

3. Подключите USB-донгл (VID 10D6, PID B011) или сопрягите одну гарнитуру DP-HS-1015 с Windows. Включите гарнитуру в нужном режиме. Окно можно снова открыть двойным щелчком по значку в трее.

Дополнительная утилита **DPHS1015Probe.exe** использует то же окружение Python. Она читает HID-дескрипторы и сводку входящих отчётов без отправки команд.

~~~powershell
.\DPHS1015Probe.exe --seconds 10
~~~

Если скачали только пробник, сначала выполните `.\DPHS1015Probe.exe --setup`. Контрольные суммы можно вычислить командой `Get-FileHash -Algorithm SHA256 .\DPHS1015Tool.exe, .\DPHS1015Probe.exe` и сверить с **SHA256SUMS.txt**.

### Как читать показания

- **2,4 ГГц** использует ответ GetBattVal через HID-интерфейс донгла. За один опрос выполняется до трёх запросов чтения. Берётся среднее по порядку значение из ответов (при двух ответах — большее). Гарнитура должна отвечать донглу в режиме 2,4 ГГц. Возможны тайм-ауты и колебания примерно на 1–2 процентных пункта. Заряд по данным устройства приблизительный.
- **Bluetooth** использует свойство батареи Windows для DP-HS-1015 Hands-Free AG. Значение может обновляться с задержкой или отсутствовать. Гарнитура обнаруживается по имени, которое сообщает Windows. Предполагается работа с одной гарнитурой этой модели.
- **Расход** оценивается в процентных пунктах в час по восьми или более замерам за окно 30–60 минут. Скользящая медиана сглаживает показания, изменения до одного пункта отбрасываются, а оставшийся тренд оценивается линейной регрессией. При медленном разряде приложение может продолжать сбор данных или сохранять прежнюю оценку. Зарядка определяется по устойчивому росту, так как подтверждённый ответ GetBattVal не содержит флага зарядки. Между замерами интерфейс может показывать оценку заряда.
- **Локальные данные** хранятся в `%LOCALAPPDATA%\DPHS1015Tool`. В этой папке находятся история замеров SQLite и журнал диагностики. Перед отправкой журнала проверьте, какие сведения об устройстве в него попали.

### Сборка из исходников

Выполните команды из папки проекта в PowerShell. Компилятор .NET Framework создаёт два запускателя и **SHA256SUMS.txt** в `dist\release`. В запускатели вшиты исходники проекта. Зависимости Python устанавливаются локально при настройке.

~~~powershell
.\build-release.ps1
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r runtime-requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -v
.\.venv\Scripts\python.exe dphs1015tool.py
~~~

Для локальной сборки PyInstaller со встроенными зависимостями выполните `.\build.ps1` при доступном в PATH Python 3.12. Результат — `dist\DPHS1015Tool\DPHS1015Tool.exe` (храните всю папку вместе) и `dist\DPHS1015Probe.exe`.

### Лицензия

Лицензия проекта отсутствует.
