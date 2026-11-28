from __future__ import annotations

import ctypes, json, os, queue, sqlite3, subprocess, sys, threading, time, traceback, winreg
from collections import deque
from contextlib import closing
from ctypes import wintypes
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from typing import Optional

import hid
from PySide6.QtCore import QObject, Property, QTimer, Qt, Signal, Slot, QUrl
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

APP_NAME = "DPHS1015Tool"
DISPLAY_NAME = "DP-HS-1015 Monitor"
VID, PID = 0x10D6, 0xB011
BATTERY_KEY = "{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2"
BT_DEVICE_NAME = "DP-HS-1015"
HFP_SERVICE_UUID16 = 0x111E
DONGLE_POLL_SECONDS = 60.0
RADIO_CONNECTION_GRACE_SECONDS = 10 * 60
RATE_WINDOW_MIN_SECONDS = 30 * 60
RATE_WINDOW_MAX_SECONDS = 60 * 60
RATE_MIN_POINTS = 8
RATE_NOISE_FLOOR = 1.0
DB_PERIODIC_SECONDS = 30.0
CHARGE_DETECT_SECONDS = 15 * 60
CHARGE_MIN_SPAN_SECONDS = 5 * 60
CHARGE_MIN_POINTS = 6
CHARGE_RISE_THRESHOLD = 3.0
CHARGE_EXIT_DROP = 2.0
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / APP_NAME
STATE_PATH = DATA_DIR / "state.json"
HISTORY_PATH = DATA_DIR / "history.jsonl"
DIAG_PATH = DATA_DIR / "diagnostics.log"
MEASUREMENTS_DB_PATH = DATA_DIR / "measurements.db"
HFP_RESTORE_MARKER = DATA_DIR / "hfp_restore_pending"
FF90_IO_LOCK = threading.Lock()
DB_IO_LOCK = threading.Lock()


def now_utc(): return datetime.now(timezone.utc)
def iso_now(): return now_utc().isoformat()
def parse_dt(v):
    try: return datetime.fromisoformat(v) if v else None
    except Exception: return None


def resource_path(name: str) -> Path:
    """Return a project resource both from source and a PyInstaller bundle."""
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return root / name


def calculate_window_drain(readings):
    """Estimate %/hour from a robust 30–60 minute trend.

    Five-point medians suppress single GetBattVal jumps.  A one percentage-point
    end-to-end change is treated as quantisation noise, then least squares is
    applied to the smoothed series.  ``None`` means that the window is not yet
    long or convincing enough to update the persisted rate.
    """
    clean = sorted((t, float(level)) for t, level in readings if t is not None)
    if not clean:
        return None
    newest = clean[-1][0]
    clean = [(t, v) for t, v in clean if (newest - t).total_seconds() <= RATE_WINDOW_MAX_SECONDS]
    if len(clean) < RATE_MIN_POINTS:
        return None
    span = (clean[-1][0] - clean[0][0]).total_seconds()
    if span < RATE_WINDOW_MIN_SECONDS:
        return None

    values = [v for _, v in clean]
    smooth = []
    for i in range(len(values)):
        lo, hi = max(0, i - 2), min(len(values), i + 3)
        smooth.append(float(median(values[lo:hi])))

    edge = max(2, min(6, len(smooth) // 4))
    robust_drop = median(smooth[:edge]) - median(smooth[-edge:])
    if robust_drop <= RATE_NOISE_FLOOR:
        return None

    t0 = clean[0][0]
    xs = [(t - t0).total_seconds() / 3600 for t, _ in clean]
    x_mean, y_mean = sum(xs) / len(xs), sum(smooth) / len(smooth)
    denom = sum((x - x_mean) ** 2 for x in xs)
    if denom <= 0:
        return None
    slope = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, smooth)) / denom
    rate = -slope
    return rate if 0.1 <= rate <= 20.0 else None


def detect_charging_trend(readings):
    """Infer charging conservatively; GetBattVal exposes no charging flag."""
    clean=sorted((t,float(level)) for t,level in readings if t is not None)
    if not clean:return False
    newest=clean[-1][0]
    clean=[item for item in clean if (newest-item[0]).total_seconds()<=CHARGE_DETECT_SECONDS]
    if len(clean)<CHARGE_MIN_POINTS or (clean[-1][0]-clean[0][0]).total_seconds()<CHARGE_MIN_SPAN_SECONDS:return False
    edge=min(3,len(clean)//2)
    rise=median(v for _,v in clean[-edge:])-median(v for _,v in clean[:edge])
    if rise<CHARGE_RISE_THRESHOLD:return False
    t0=clean[0][0];xs=[(t-t0).total_seconds()/3600 for t,_ in clean];ys=[v for _,v in clean]
    xm=sum(xs)/len(xs);ym=sum(ys)/len(ys);denom=sum((x-xm)**2 for x in xs)
    slope=0 if denom<=0 else sum((x-xm)*(y-ym) for x,y in zip(xs,ys))/denom
    return slope>=4.0


def detect_charge_end(readings,peak):
    """End inferred charging only after a sustained two-point fall from its peak."""
    if peak is None:return False
    clean=sorted((t,float(level)) for t,level in readings if t is not None)
    if len(clean)<CHARGE_MIN_POINTS:return False
    recent=clean[-CHARGE_MIN_POINTS:]
    if (recent[-1][0]-recent[0][0]).total_seconds()<CHARGE_MIN_SPAN_SECONDS:return False
    return median(v for _,v in recent[-3:])<=float(peak)-CHARGE_EXIT_DROP


def trend_key_for(source,mode):
    """Group manual and automatic readings from the same physical channel."""
    if source in ("bluetooth-live","manual-bt-sync"):channel="bluetooth"
    elif source.startswith("radio-"):channel="radio"
    else:channel=source
    return channel,mode


def log(msg: str):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        with DIAG_PATH.open("a", encoding="utf-8") as f:
            f.write(f"[{datetime.now().isoformat(timespec='seconds')}] {msg}\n")
    except Exception:
        pass


def init_measurements_db(db_path=MEASUREMENTS_DB_PATH):
    Path(db_path).parent.mkdir(parents=True,exist_ok=True)
    with DB_IO_LOCK, closing(sqlite3.connect(db_path,timeout=5)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        db.execute("""
            CREATE TABLE IF NOT EXISTS battery_measurements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recorded_at TEXT NOT NULL,
                measurement_type TEXT NOT NULL,
                battery_level REAL,
                source TEXT,
                mode TEXT,
                is_exact INTEGER NOT NULL DEFAULT 0,
                is_valid INTEGER NOT NULL DEFAULT 1,
                drain_rate REAL,
                metadata_json TEXT
            )
        """)
        columns={row[1] for row in db.execute("PRAGMA table_info(battery_measurements)")}
        if "is_valid" not in columns:db.execute("ALTER TABLE battery_measurements ADD COLUMN is_valid INTEGER NOT NULL DEFAULT 1")
        db.execute("CREATE INDEX IF NOT EXISTS idx_battery_measurements_time ON battery_measurements(recorded_at)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_battery_measurements_exact_time ON battery_measurements(is_exact, recorded_at)")
        db.commit()


def insert_measurement(measurement_type,level,source,mode,is_exact,drain_rate,metadata=None,recorded_at=None,db_path=MEASUREMENTS_DB_PATH):
    stamp=(recorded_at or now_utc()).isoformat()
    payload=json.dumps(metadata or {},ensure_ascii=False,separators=(",",":"))
    with DB_IO_LOCK, closing(sqlite3.connect(db_path,timeout=5)) as db:
        db.execute("""
            INSERT INTO battery_measurements
                (recorded_at,measurement_type,battery_level,source,mode,is_exact,drain_rate,metadata_json)
            VALUES (?,?,?,?,?,?,?,?)
        """,(stamp,measurement_type,None if level is None else float(level),source,mode,1 if is_exact else 0,
             None if drain_rate is None else float(drain_rate),payload))
        db.commit()


def load_history_points(hours,db_path=MEASUREMENTS_DB_PATH,max_points=160,reference_time=None):
    """Load valid exact measurements for a UI time range and downsample only for drawing."""
    hours=max(1,min(72,int(hours)));end=reference_time or now_utc();start=end-timedelta(hours=hours)
    with DB_IO_LOCK,closing(sqlite3.connect(db_path,timeout=5)) as db:
        rows=db.execute(
            "SELECT recorded_at,battery_level FROM battery_measurements "
            "WHERE is_exact=1 AND is_valid=1 AND battery_level IS NOT NULL AND recorded_at>=? "
            "ORDER BY recorded_at",(start.isoformat(),)).fetchall()
    parsed=[]
    for stamp,level in rows:
        moment=parse_dt(stamp)
        if moment is not None:parsed.append((moment,max(0,min(100,int(round(level))))))
    if len(parsed)>max_points:
        indices=sorted({round(i*(len(parsed)-1)/(max_points-1)) for i in range(max_points)})
        parsed=[parsed[i] for i in indices]
    span=max(1.0,(end-start).total_seconds());long_label=hours>24
    return [{"level":level,"time":moment.astimezone().strftime("%d.%m %H:%M" if long_label else "%H:%M"),
             "position":max(0.0,min(1.0,(moment-start).total_seconds()/span))} for moment,level in parsed]
def ps(script: str, timeout=8):
    cp = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                        capture_output=True, text=True, encoding="utf-8", errors="replace",
                        timeout=timeout, creationflags=0x08000000)
    if cp.returncode:
        raise RuntimeError(cp.stderr.strip() or f"PowerShell exited {cp.returncode}")
    return cp.stdout.strip()


def query_windows():
    script = rf"""
$ErrorActionPreference='SilentlyContinue'
$devices=Get-PnpDevice -PresentOnly
$usb=@($devices | Where-Object {{ $_.InstanceId -match 'VID_10D6&PID_B011' }}).Count -gt 0
$ag=@($devices | Where-Object {{ $_.FriendlyName -eq '{BT_DEVICE_NAME} Hands-Free AG' }} | Select-Object -First 2)
$battery=$null
if($ag.Count -eq 1){{ $bp=Get-PnpDeviceProperty -InstanceId $ag[0].InstanceId -KeyName '{BATTERY_KEY}'; if($bp -and $bp.Data -ne $null){{ $battery=[int]$bp.Data }} }}
[pscustomobject]@{{usbPresent=$usb;battery=$battery}} | ConvertTo-Json -Compress
"""
    out = ps(script)
    return json.loads(out) if out else {}



def query_radio_battery_dongle(samples=3, per_sample_timeout=.75):
    """Read exact battery percent from Actions GetBattVal over the USB dongle."""
    if not FF90_IO_LOCK.acquire(timeout=2.0):
        raise TimeoutError("FF90 HID is busy")
    d = None
    try:
        infos = hid.enumerate(VID, PID)
        ff90 = next((x for x in infos if int(x.get("usage_page") or 0) == 0xFF90), None)
        if ff90 is None:
            raise RuntimeError("FF90 vendor HID interface not found")
        d = hid.device()
        values = []
        d.open_path(ff90["path"]); d.set_nonblocking(1)
        for _ in range(max(1, int(samples))):
            while True:
                try: old = d.read(64)
                except Exception: break
                if not old: break
            packet = bytearray(64)
            # Actions ActHID_GetBattVal: report=0x55, command=0x65,
            # remote index=1, second argument=0. Reply byte 3 is percent.
            packet[0]=0x55; packet[1]=0x65; packet[2]=1; packet[3]=0
            wrote=d.write(bytes(packet))
            if wrote <= 0:
                raise RuntimeError(f"GetBattVal HID write failed: {d.error()}")
            end=time.monotonic()+per_sample_timeout
            while time.monotonic() < end:
                raw=d.read(64)
                if raw:
                    raw=bytes(raw)
                    if len(raw)>=4 and raw[0]==0x55 and raw[1]==0x65 and raw[2]==1:
                        level=int(raw[3])
                        if 0 <= level <= 100:
                            values.append(level); break
                time.sleep(.008)
            time.sleep(.04)
        if not values:
            raise TimeoutError("dongle GetBattVal did not answer")
        values.sort(); level=values[len(values)//2]
        log(f"Dongle exact radio battery={level}% samples={values}")
        return level
    finally:
        if d is not None:
            try: d.close()
            except Exception: pass
        FF90_IO_LOCK.release()


class _BtAddressUnion(ctypes.Union):
    _fields_ = [("ullLong", ctypes.c_ulonglong), ("rgBytes", ctypes.c_ubyte * 6)]


class _BtAddress(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("u", _BtAddressUnion)]


class _SystemTime(ctypes.Structure):
    _fields_ = [("wYear", wintypes.WORD), ("wMonth", wintypes.WORD), ("wDayOfWeek", wintypes.WORD),
                ("wDay", wintypes.WORD), ("wHour", wintypes.WORD), ("wMinute", wintypes.WORD),
                ("wSecond", wintypes.WORD), ("wMilliseconds", wintypes.WORD)]


class _BtDeviceInfo(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("Address", _BtAddress), ("ulClassofDevice", wintypes.ULONG),
                ("fConnected", wintypes.BOOL), ("fRemembered", wintypes.BOOL), ("fAuthenticated", wintypes.BOOL),
                ("stLastSeen", _SystemTime), ("stLastUsed", _SystemTime), ("szName", wintypes.WCHAR * 248)]


class _BtDeviceSearchParams(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("fReturnAuthenticated", wintypes.BOOL),
                ("fReturnRemembered", wintypes.BOOL), ("fReturnUnknown", wintypes.BOOL),
                ("fReturnConnected", wintypes.BOOL), ("fIssueInquiry", wintypes.BOOL),
                ("cTimeoutMultiplier", ctypes.c_ubyte), ("hRadio", wintypes.HANDLE)]


class _BtFindRadioParams(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD)]


class _Guid(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


def _guid16(value: int):
    g = _Guid(); g.Data1 = value; g.Data2 = 0; g.Data3 = 0x1000
    for i, v in enumerate(bytes.fromhex("800000805F9B34FB")): g.Data4[i] = v
    return g


def query_bt_connected():
    """Read the Classic Bluetooth connection bit without issuing an inquiry."""
    bt=ctypes.WinDLL("bthprops.cpl",use_last_error=True)
    first=bt.BluetoothFindFirstDevice
    first.argtypes=[ctypes.POINTER(_BtDeviceSearchParams),ctypes.POINTER(_BtDeviceInfo)];first.restype=wintypes.HANDLE
    nxt=bt.BluetoothFindNextDevice
    nxt.argtypes=[wintypes.HANDLE,ctypes.POINTER(_BtDeviceInfo)];nxt.restype=wintypes.BOOL
    close=bt.BluetoothFindDeviceClose
    close.argtypes=[wintypes.HANDLE];close.restype=wintypes.BOOL
    sp=_BtDeviceSearchParams();sp.dwSize=ctypes.sizeof(sp)
    sp.fReturnAuthenticated=sp.fReturnRemembered=sp.fReturnUnknown=sp.fReturnConnected=True
    sp.fIssueInquiry=False;sp.cTimeoutMultiplier=1;sp.hRadio=None
    di=_BtDeviceInfo();di.dwSize=ctypes.sizeof(di);handle=first(ctypes.byref(sp),ctypes.byref(di))
    if not handle:return False
    try:
        while True:
            if di.szName.strip().casefold() == BT_DEVICE_NAME.casefold() and di.fConnected:
                return True
            di.dwSize=ctypes.sizeof(di)
            if not nxt(handle,ctypes.byref(di)):break
        return False
    finally:close(handle)


def restore_windows_hfp_service():
    """Restore the HFP service if an older build left its recovery marker."""
    bt = ctypes.WinDLL("bthprops.cpl", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    close_handle = k32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]; close_handle.restype = wintypes.BOOL
    first_radio = bt.BluetoothFindFirstRadio
    first_radio.argtypes = [ctypes.POINTER(_BtFindRadioParams), ctypes.POINTER(wintypes.HANDLE)]
    first_radio.restype = wintypes.HANDLE
    close_radio_find = bt.BluetoothFindRadioClose
    close_radio_find.argtypes = [wintypes.HANDLE]; close_radio_find.restype = wintypes.BOOL
    first_dev = bt.BluetoothFindFirstDevice
    first_dev.argtypes = [ctypes.POINTER(_BtDeviceSearchParams), ctypes.POINTER(_BtDeviceInfo)]
    first_dev.restype = wintypes.HANDLE
    next_dev = bt.BluetoothFindNextDevice
    next_dev.argtypes = [wintypes.HANDLE, ctypes.POINTER(_BtDeviceInfo)]; next_dev.restype = wintypes.BOOL
    close_dev_find = bt.BluetoothFindDeviceClose
    close_dev_find.argtypes = [wintypes.HANDLE]; close_dev_find.restype = wintypes.BOOL
    set_state = bt.BluetoothSetServiceState
    set_state.argtypes = [wintypes.HANDLE, ctypes.POINTER(_BtDeviceInfo), ctypes.POINTER(_Guid), wintypes.DWORD]
    set_state.restype = wintypes.DWORD

    rp = _BtFindRadioParams(); rp.dwSize = ctypes.sizeof(rp)
    radio = wintypes.HANDLE(); radio_find = first_radio(ctypes.byref(rp), ctypes.byref(radio))
    if not radio_find:
        raise OSError(ctypes.get_last_error(), "Bluetooth radio not found")
    try:
        sp = _BtDeviceSearchParams(); sp.dwSize = ctypes.sizeof(sp)
        sp.fReturnAuthenticated = sp.fReturnRemembered = sp.fReturnUnknown = sp.fReturnConnected = True
        sp.fIssueInquiry = False; sp.cTimeoutMultiplier = 1; sp.hRadio = radio
        di = _BtDeviceInfo(); di.dwSize = ctypes.sizeof(di)
        h = first_dev(ctypes.byref(sp), ctypes.byref(di)); found = None
        if h:
            try:
                while True:
                    if di.szName.strip().casefold() == BT_DEVICE_NAME.casefold():
                        if found is not None:
                            raise RuntimeError("Several DP-HS-1015 Bluetooth devices found")
                        found = _BtDeviceInfo()
                        ctypes.memmove(ctypes.byref(found), ctypes.byref(di), ctypes.sizeof(di))
                    di.dwSize = ctypes.sizeof(di)
                    if not next_dev(h, ctypes.byref(di)): break
            finally:
                close_dev_find(h)
        if found is None:
            raise RuntimeError("DP-HS-1015 Bluetooth device not found")
        service = _guid16(HFP_SERVICE_UUID16)
        return int(set_state(radio, ctypes.byref(found), ctypes.byref(service), 1))
    finally:
        close_radio_find(radio_find)
        close_handle(radio)


def recover_hfp_service_if_needed():
    if not HFP_RESTORE_MARKER.exists(): return
    try:
        rc = restore_windows_hfp_service()
        log(f"HFP crash recovery enable rc={rc}")
        if rc == 0: HFP_RESTORE_MARKER.unlink(missing_ok=True)
    except Exception as e:
        log(f"HFP crash recovery failed: {e!r}")


@dataclass
class State:
    last_exact_level: Optional[int] = None
    last_exact_time: Optional[str] = None
    last_exact_source: Optional[str] = None
    last_cache: Optional[int] = None
    last_cache_time: Optional[str] = None
    drain_rate: float = 1.5
    samples: int = 0
    mode: str = "unknown"
    mode_time: Optional[str] = None
    mode_source: Optional[str] = None
    notified: Optional[int] = None
    rate_version: int = 1
    charging: bool = False
    charging_since: Optional[str] = None
    charging_peak: Optional[int] = None
    discharge_since: Optional[str] = None


def load_state():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not STATE_PATH.exists(): return State()
    try:
        raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return State(**{k:v for k,v in raw.items() if k in State.__annotations__})
    except Exception as e:
        log(f"state load failed: {e!r}")
        return State()


def save_state(s: State):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(s), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STATE_PATH)


def history(kind, level, **extra):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with HISTORY_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"time":iso_now(),"kind":kind,"level":level,**extra}, ensure_ascii=False)+"\n")


def startup_cmd():
    launcher = os.environ.get("DPHS1015TOOL_LAUNCHER")
    if launcher:
        return f'"{launcher}" --background'
    if getattr(sys, "frozen", False): return f'"{sys.executable}" --background'
    return f'"{sys.executable}" "{Path(__file__).resolve()}" --background'


def autostart_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
            return bool(winreg.QueryValueEx(k, APP_NAME)[0])
    except OSError: return False


def set_autostart(enabled):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
        if enabled: winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, startup_cmd())
        else:
            try: winreg.DeleteValue(k, APP_NAME)
            except FileNotFoundError: pass


class Probe(threading.Thread):
    """Strictly passive HID listener: no write/send_feature_report calls."""
    def __init__(self, q):
        super().__init__(daemon=True, name="DPHS passive HID")
        self.q, self.stop_evt, self.devs = q, threading.Event(), []

    def stop(self): self.stop_evt.set()

    def run(self):
        for info in hid.enumerate(VID, PID):
            try:
                d=hid.device(); d.open_path(info["path"]); d.set_nonblocking(1)
                self.devs.append((info,d))
                desc=bytes(d.get_report_descriptor())
                inp=(b"\x81\x02" in desc or b"\x82\x02\x01" in desc)
                out=(b"\x91\x02" in desc)
                log(f"HID usage_page=0x{int(info.get('usage_page') or 0):04X} usage=0x{int(info.get('usage') or 0):04X} input={inp} output={out} desc={desc.hex(' ')}")
            except Exception as e: log(f"HID open failed: {e!r}")
        while not self.stop_evt.is_set():
            for info,d in list(self.devs):
                try:
                    up=int(info.get("usage_page") or 0)
                    if up==0xFF90:
                        if not FF90_IO_LOCK.acquire(blocking=False):
                            continue
                        try: r=d.read(64)
                        finally: FF90_IO_LOCK.release()
                    else:
                        r=d.read(64)
                    if r:
                        raw=bytes(r)
                        log(f"HID RX up=0x{up:04X}, report=0x{raw[0]:02X}, bytes={len(raw)}")
                        self.q.put(("hid",up,raw))
                except Exception as e: log(f"HID read failed: {e!r}")
            time.sleep(.02)
        for _,d in self.devs:
            try:d.close()
            except Exception:pass


class Monitor:
    def __init__(self):
        self.s=load_state(); self.lock=threading.RLock(); self.q=queue.Queue()
        if self.s.rate_version < 2:
            self.s.drain_rate=1.5; self.s.samples=0; self.s.rate_version=2; save_state(self.s)
        self.usb=False; self.cache=None; self.error=None; self.running=True; self.bt_connected=False; self.headset_connected=False
        self.radio_exact=None; self.radio_exact_time=None; self.radio_error=None
        self.radio_lock=threading.Lock(); self.radio_last_attempt=0.0
        self.last_db_write_monotonic=0.0
        try:init_measurements_db()
        except Exception as e:log(f"measurements DB init failed: {e!r}")
        self.exact_history=deque(maxlen=180)
        self.calibration_history=deque(maxlen=180);self.charge_history=deque(maxlen=30);self.trend_key=None
        self._load_exact_history()
        recover_hfp_service_if_needed()
        # A recent direct HID/radio observation survives a quick app restart.
        # Windows' Bluetooth flag alone is not allowed to override it.
        if self.s.mode not in ("bluetooth","radio"): self.s.mode="unknown"
        mode_time=parse_dt(self.s.mode_time);mode_age=None if mode_time is None else (now_utc()-mode_time).total_seconds()
        trusted_source=self.s.mode_source in ("hid-event","radio-dongle")
        self.mode_confirmed=bool(trusted_source and mode_age is not None and 0<=mode_age<=12*3600)
        self.last_radio_proof_time=mode_time if self.mode_confirmed and self.s.mode=="radio" else None
        self.headset_connected=bool(self.last_radio_proof_time and mode_age<=RADIO_CONNECTION_GRACE_SECONDS)
        self.live_bt=False
        self.probe=Probe(self.q); self.probe.start()

    def _load_exact_history(self):
        cutoff=now_utc()-timedelta(seconds=RATE_WINDOW_MAX_SECONDS)
        try:
            with DB_IO_LOCK,closing(sqlite3.connect(MEASUREMENTS_DB_PATH,timeout=5)) as db:
                rows=db.execute("SELECT recorded_at,battery_level,source,mode FROM battery_measurements WHERE is_exact=1 AND is_valid=1 AND recorded_at>=? AND battery_level IS NOT NULL ORDER BY recorded_at",(cutoff.isoformat(),)).fetchall()
            valid=[]
            for stamp,level,source,mode in rows:
                parsed=parse_dt(stamp)
                if parsed:
                    point=(parsed,max(0,min(100,int(level))));self.exact_history.append(point);valid.append((point,source,mode))
            if valid:
                self.trend_key=trend_key_for(valid[-1][1],valid[-1][2]);segment=[]
                for point,source,mode in reversed(valid):
                    if trend_key_for(source,mode)!=self.trend_key:break
                    segment.append(point)
                for point in reversed(segment):self.calibration_history.append(point);self.charge_history.append(point)
                return
        except Exception as e:
            log(f"measurements DB history load failed: {e!r}")
        if not HISTORY_PATH.exists():return
        try:
            for line in HISTORY_PATH.read_text(encoding="utf-8").splitlines()[-1000:]:
                row=json.loads(line); stamp=parse_dt(row.get("time")); level=row.get("level")
                if stamp and stamp>=cutoff and level is not None and row.get("kind") in ("exact","exact-refresh"):
                    self.exact_history.append((stamp,max(0,min(100,int(level)))))
        except Exception as e:
            log(f"history load failed: {e!r}")

    def _write_measurement(self,measurement_type,level,source,is_exact,metadata=None,stamp=None):
        try:
            insert_measurement(measurement_type,level,source,self.s.mode,is_exact,self.s.drain_rate,metadata,stamp)
            self.last_db_write_monotonic=time.monotonic()
        except Exception as e:
            log(f"measurement DB write failed: {e!r}")

    def record_periodic_state(self):
        if time.monotonic()-self.last_db_write_monotonic<DB_PERIODIC_SECONDS:return
        with self.lock:
            estimate=self.estimate();cache=self.cache;last_exact=parse_dt(self.s.last_exact_time)
            age=None if last_exact is None else max(0,(now_utc()-last_exact).total_seconds())
            if not self.headset_connected:level=None;kind="unavailable";source="connection-monitor"
            elif estimate is not None:level=estimate;kind="estimate";source="drain-model"
            elif cache is not None:level=cache;kind="cached";source="windows-cache"
            else:level=None;kind="unavailable";source="monitor"
            metadata={"last_exact_age_seconds":age,"usb_present":self.usb,"headset_connected":self.headset_connected,
                      "bt_connected":self.bt_connected,"mode_confirmed":self.mode_confirmed,"charging":self.s.charging,
                      "radio_error":self.radio_error,"windows_error":self.error}
        self._write_measurement(kind,level,source,False,metadata)

    def _update_charging_state(self,t,level):
        if self.s.charging:
            self.s.charging_peak=max(level,self.s.charging_peak if self.s.charging_peak is not None else level)
            if detect_charge_end(self.charge_history,self.s.charging_peak):
                peak=self.s.charging_peak;self.s.charging=False;self.s.charging_peak=None
                self.s.discharge_since=t.isoformat();self.s.samples=0
                return "charging-end",{"peak_level":peak,"new_discharge_level":level}
        elif detect_charging_trend(self.charge_history):
            self.s.charging=True;self.s.charging_since=t.isoformat();self.s.charging_peak=level
            self.s.discharge_since=None;self.s.samples=0
            return "charging-start",{"detected_after_rise":CHARGE_RISE_THRESHOLD}
        return None,None

    def close(self):
        self.running=False; self.probe.stop()
        recover_hfp_service_if_needed()
        save_state(self.s)

    def on_hid(self, up, raw):
        # GetBattVal replies are also passive, high-confidence radio link proof.
        if up==0xFF90 and len(raw)>=4 and raw[0]==0x55 and raw[1]==0x65 and raw[2]==1 and 0<=raw[3]<=100:
            with self.lock:
                self.last_radio_proof_time=now_utc();self.headset_connected=True
                self.s.mode="radio";self.s.mode_time=iso_now();self.s.mode_source="radio-dongle"
                self.mode_confirmed=True;self.live_bt=False;self.radio_error=None
                self.radio_exact=int(raw[3]);self.radio_exact_time=self.s.mode_time;save_state(self.s)
            self.record_exact(raw[3],"radio-hid-battery")
            return
        # Observed on this exact dongle: FF90 / 55 6B 01/00 + BT MAC + device name
        if up==0xFF90 and len(raw)>=19 and raw[0]==0x55 and raw[1]==0x6B:
            mode="bluetooth" if raw[2]==1 else "radio"
            with self.lock:
                self.s.mode=mode; self.s.mode_time=iso_now();self.s.mode_source="hid-event";self.live_bt=(mode=="bluetooth")
                self.mode_confirmed=True;self.headset_connected=True
                if mode=="radio":self.last_radio_proof_time=now_utc()
                if mode=="bluetooth": self.radio_exact=self.radio_exact_time=None
                save_state(self.s)
            self._write_measurement("mode-event",self.estimate(),"hid-event",False,{"hid_usage_page":hex(up),"new_mode":mode})
            # Sync exact charge immediately after a confirmed mode switch.
            if mode=="bluetooth":
                threading.Thread(target=self.refresh, daemon=True, name="BT battery sync").start()
            else:
                threading.Thread(target=lambda:self.refresh_radio_battery(force=True), daemon=True, name="2.4G dongle battery sync").start()

    def record_exact(self, level, source):
        level=max(0,min(100,int(level))); t=now_utc()
        with self.lock:
            key=trend_key_for(source,self.s.mode)
            if key!=self.trend_key:
                was_charging=self.s.charging
                self.trend_key=key;self.calibration_history.clear();self.charge_history.clear()
                self.s.charging=False;self.s.charging_since=None;self.s.charging_peak=None
                self.s.discharge_since=t.isoformat();self.s.samples=0
                if was_charging:log(f"charging inference reset after measurement source change to {key!r}")
            # Keep one trend point per physical polling interval.  UI/manual
            # refreshes inside that interval only refresh the timestamp.
            add_point=not self.exact_history or (t-self.exact_history[-1][0]).total_seconds()>=45
            if add_point:
                self.exact_history.append((t,level))
                self.calibration_history.append((t,level));self.charge_history.append((t,level))
                cutoff=t-timedelta(seconds=RATE_WINDOW_MAX_SECONDS)
                while self.exact_history and self.exact_history[0][0]<cutoff:self.exact_history.popleft()
                while self.calibration_history and self.calibration_history[0][0]<cutoff:self.calibration_history.popleft()
                charge_cutoff=t-timedelta(minutes=15)
                while self.charge_history and self.charge_history[0][0]<charge_cutoff:self.charge_history.popleft()
                charge_event,charge_meta=self._update_charging_state(t,level)
                if not self.s.charging:
                    discharge_since=parse_dt(self.s.discharge_since)
                    rate_points=[item for item in self.calibration_history if discharge_since is None or item[0]>=discharge_since]
                    measured=calculate_window_drain(rate_points)
                    if measured is not None:
                        self.s.drain_rate=measured if self.s.samples==0 else self.s.drain_rate*.7+measured*.3
                        self.s.samples+=1
            else:charge_event=charge_meta=None
            self.s.last_exact_level=level; self.s.last_exact_time=t.isoformat(); self.s.last_exact_source=source; self.s.notified=None; save_state(self.s)
        if add_point:
            history("exact",level,source=source,rate=self.s.drain_rate,window_minutes=RATE_WINDOW_MAX_SECONDS//60)
            self._write_measurement("charging-exact" if self.s.charging else "exact",level,source,True,
                                    {"rate_window_minutes":RATE_WINDOW_MAX_SECONDS//60,"charging":self.s.charging,
                                     "trend_source":source,"trend_mode":self.s.mode},t)
            if charge_event:self._write_measurement(charge_event,level,"trend-detector",False,charge_meta,t)

    def estimate(self):
        with self.lock:
            if self.s.last_exact_level is None:return None
            if self.s.charging:return float(self.s.last_exact_level)
            t=parse_dt(self.s.last_exact_time)
            if not t:return float(self.s.last_exact_level)
            h=max(0,(now_utc()-t).total_seconds()/3600)
            return max(0.,self.s.last_exact_level-self.s.drain_rate*h)

    def refresh(self):
        with self.lock:radio_priority=self.s.mode=="radio" and self.mode_confirmed
        try:
            r=query_windows(); b=r.get("battery");bt_connected=query_bt_connected()
            record_bt=False
            with self.lock:
                radio_priority=self.s.mode=="radio" and self.mode_confirmed
                self.usb=bool(r.get("usbPresent")); self.cache=int(b) if b is not None else None
                self.bt_connected=bt_connected;self.error=None
                if self.cache is not None:
                    self.s.last_cache=self.cache; self.s.last_cache_time=iso_now()
                if bt_connected and not radio_priority:
                    self.headset_connected=True;self.s.mode="bluetooth";self.s.mode_time=iso_now()
                    self.s.mode_source="windows-connected"
                    self.live_bt=True;self.mode_confirmed=True;record_bt=self.cache is not None
                elif radio_priority:
                    self.live_bt=False
                else:
                    self.live_bt=False
                    if self.s.mode=="bluetooth":self.headset_connected=False
                save_state(self.s)
            if record_bt:self.record_exact(self.cache,"bluetooth-live")
        except Exception as e:
            self.error=str(e); log(f"Windows query failed: {e!r}")
        # On process start a mode-switch event may already have been missed.
        # A successful dongle GetBattVal is itself proof that the 2.4G remote is live.
        if self.usb and (not self.bt_connected or radio_priority):
            self.refresh_radio_battery()
        elif not self.bt_connected and not radio_priority:
            with self.lock:
                self.headset_connected=False;self.s.charging=False;self.s.charging_since=None;self.s.charging_peak=None
                save_state(self.s)
        self.record_periodic_state()

    def refresh_radio_battery(self, force=False):
        now=time.monotonic()
        retry_after = DONGLE_POLL_SECONDS
        if not force and now-self.radio_last_attempt < retry_after: return self.radio_exact
        if not self.radio_lock.acquire(blocking=False): return self.radio_exact
        self.radio_last_attempt=now
        try:
            level=query_radio_battery_dongle(); stamp=iso_now()
            with self.lock:
                self.radio_exact=level; self.radio_exact_time=stamp; self.radio_error=None
                self.s.mode="radio"; self.s.mode_time=stamp;self.s.mode_source="radio-dongle"
                self.last_radio_proof_time=now_utc()
                self.mode_confirmed=True; self.live_bt=False;self.headset_connected=True
                save_state(self.s)
            self.record_exact(level,"radio-dongle")
            return level
        except Exception as e:
            with self.lock:
                self.radio_error=str(e);self.radio_exact=None;self.radio_exact_time=None
                proof_age=None if self.last_radio_proof_time is None else (now_utc()-self.last_radio_proof_time).total_seconds()
                proof_fresh=proof_age is not None and 0<=proof_age<=RADIO_CONNECTION_GRACE_SECONDS
                if not self.bt_connected and not proof_fresh:
                    self.headset_connected=False;self.s.charging=False;self.s.charging_since=None;self.s.charging_peak=None
                    save_state(self.s)
            log(f"Dongle radio battery failed: {e!r}")
            return None
        finally:
            self.radio_lock.release()

    def force_sync(self):
        with self.lock: bt_connected=self.bt_connected;radio_priority=self.s.mode=="radio" and self.mode_confirmed
        if not bt_connected or radio_priority:
            level=self.refresh_radio_battery(force=True)
            return (True,f"Точный заряд через донгл: {level}%") if level is not None else (True,"Гарнитура ещё не ответила донглу. Приложение повторит запрос автоматически.")
        self.refresh()
        if self.cache is None:return False,"Windows не отдаёт значение батареи."
        if self.s.last_exact_level!=self.cache:self.record_exact(self.cache,"manual-bt-sync")
        return True,f"Точный заряд: {self.cache}%"

    def snap(self):
        with self.lock:
            return dict(usb=self.usb,cache=self.cache,error=self.error,radio_error=self.radio_error,mode=self.s.mode,
                        bt_connected=self.bt_connected,headset_connected=self.headset_connected,
                        mode_confirmed=self.mode_confirmed,live_bt=self.live_bt,exact=self.s.last_exact_level,
                        exact_time=self.s.last_exact_time,exact_source=self.s.last_exact_source,radio_exact=self.radio_exact,
                        radio_exact_time=self.radio_exact_time,rate=self.s.drain_rate,samples=self.s.samples,estimate=self.estimate(),
                        charging=self.s.charging,charging_since=self.s.charging_since,charging_peak=self.s.charging_peak)

    def recent_points(self, limit=10):
        with self.lock:
            return [{"level":level,"time":stamp.astimezone().strftime("%H:%M")} for stamp,level in list(self.exact_history)[-limit:]]

    def history_points(self,hours):
        try:return load_history_points(hours)
        except Exception as e:
            log(f"history DB read failed: {e!r}");return []


def tray_image(level, exact=False):
    im=Image.new("RGBA",(64,64),(32,32,36,255)); d=ImageDraw.Draw(im)
    d.rounded_rectangle((2,2,61,61),radius=14,outline=(220,220,225,255),width=2)
    text="?" if level is None else str(int(round(level)))
    try: font=ImageFont.truetype(r"C:\Windows\Fonts\segoeuib.ttf",25 if len(text)<=2 else 21)
    except Exception: font=ImageFont.load_default()
    box=d.textbbox((0,0),text,font=font); x=(64-(box[2]-box[0]))/2; y=(64-(box[3]-box[1]))/2-3
    d.text((x,y),text,fill=(245,245,245,255),font=font)
    if exact:d.ellipse((48,48,57,57),fill=(240,240,240,255))
    return im


class App:
    def __init__(self):
        self.m=Monitor(); self.root=tk.Tk(); self.root.title(DISPLAY_NAME); self.root.geometry("450x350"); self.root.resizable(False,False)
        self.root.protocol("WM_DELETE_WINDOW",self.root.withdraw); self.root.withdraw()
        self.vars={k:tk.StringVar(value="—") for k in ("status","battery","mode","exact","rate","usb","probe")}
        self.auto=tk.BooleanVar(value=autostart_enabled()); self.build_ui()
        self.icon=pystray.Icon(APP_NAME,tray_image(None),DISPLAY_NAME,menu=pystray.Menu(
            pystray.MenuItem("Открыть",lambda *_:self.root.after(0,self.show),default=True),
            pystray.MenuItem("Обновить",lambda *_:threading.Thread(target=self.m.refresh,daemon=True).start()),
            pystray.MenuItem("Диагностика",lambda *_:self.root.after(0,self.open_diag)),
            pystray.Menu.SEPARATOR,pystray.MenuItem("Выход",lambda *_:self.root.after(0,self.exit))))
        threading.Thread(target=self.icon.run,daemon=True).start(); threading.Thread(target=self.poll,daemon=True).start()
        self.root.after(100,self.events); self.root.after(500,self.ui_tick)

    def build_ui(self):
        f=ttk.Frame(self.root,padding=16); f.pack(fill="both",expand=True)
        ttk.Label(f,text="DP-HS-1015",font=("Segoe UI",18,"bold")).grid(row=0,column=0,columnspan=2,sticky="w")
        ttk.Label(f,textvariable=self.vars["status"]).grid(row=1,column=0,columnspan=2,sticky="w",pady=(2,12))
        for r,(title,key) in enumerate((("Заряд","battery"),("Режим","mode"),("Последний точный","exact"),("Расход","rate"),("USB-донгл","usb"),("HID-пробник","probe")),start=2):
            ttk.Label(f,text=title+":").grid(row=r,column=0,sticky="w",pady=3); ttk.Label(f,textvariable=self.vars[key]).grid(row=r,column=1,sticky="w",padx=(12,0),pady=3)
        b=ttk.Frame(f); b.grid(row=8,column=0,columnspan=2,sticky="w",pady=(14,6))
        ttk.Button(b,text="Обновить",command=lambda:threading.Thread(target=self.m.refresh,daemon=True).start()).pack(side="left")
        ttk.Button(b,text="Точный заряд сейчас",command=self.sync).pack(side="left",padx=6)
        ttk.Button(b,text="Диагностика",command=self.open_diag).pack(side="left")
        ttk.Checkbutton(f,text="Запускать вместе с Windows",variable=self.auto,command=self.toggle_auto).grid(row=9,column=0,columnspan=2,sticky="w",pady=(8,0))
        ttk.Label(f,text="Точка в иконке = свежий точный замер. В 2.4G заряд читается напрямую из USB-донгла.",wraplength=410).grid(row=10,column=0,columnspan=2,sticky="w",pady=(12,0))

    def show(self): self.root.deiconify(); self.root.lift(); self.root.focus_force()
    def open_diag(self):
        DATA_DIR.mkdir(parents=True,exist_ok=True)
        if not DIAG_PATH.exists():DIAG_PATH.write_text("No diagnostics yet.\n",encoding="utf-8")
        os.startfile(DIAG_PATH)
    def toggle_auto(self):
        try:set_autostart(bool(self.auto.get()))
        except Exception as e:self.auto.set(not self.auto.get()); messagebox.showerror(DISPLAY_NAME,str(e))
    def sync(self):
        def w():
            ok,msg=self.m.force_sync(); self.root.after(0,lambda:messagebox.showinfo(DISPLAY_NAME,msg) if ok else messagebox.showwarning(DISPLAY_NAME,msg))
        threading.Thread(target=w,daemon=True).start()
    def poll(self):
        while self.m.running:self.m.refresh(); time.sleep(10)
    def events(self):
        try:
            while True:
                e=self.m.q.get_nowait()
                if e[0]=="hid":self.m.on_hid(e[1],e[2])
        except queue.Empty:pass
        if self.m.running:self.root.after(100,self.events)
    def notify(self,level):
        if level is None:return
        v=int(level)
        for t in (20,10,5):
            if v<=t:
                if self.m.s.notified==t:return
                self.m.s.notified=t; save_state(self.m.s)
                try:self.icon.notify(f"DP-HS-1015: заряд около {v}%",DISPLAY_NAME)
                except Exception:pass
                return
    def ui_tick(self):
        s=self.m.snap(); bt_live=(s["live_bt"] and s["cache"] is not None)
        rd=parse_dt(s["radio_exact_time"]); radio_fresh=(s["radio_exact"] is not None and rd is not None and (now_utc()-rd).total_seconds() <= DONGLE_POLL_SECONDS*2)
        exact_live=bt_live or radio_fresh
        if bt_live:
            level=float(s["cache"]); btxt=f"{int(level)}% (точно, Bluetooth)"
        elif radio_fresh:
            level=float(s["radio_exact"]); btxt=f"{int(level)}% (точно, 2.4G через донгл)"
        else:
            level=s["estimate"]
            if level is None and s["cache"] is not None:btxt=f"{s['cache']}% (последний BT-кэш, не текущий)"
            elif level is None:btxt="не откалиброван"
            else:btxt=f"~{int(round(level))}% ({'калибровано' if s['samples'] else 'грубая оценка'})"
        if s["mode"]=="bluetooth":
            mt="Bluetooth (событие подтверждено)" if s["mode_confirmed"] else "Bluetooth (последний известный)"
        elif s["mode"]=="radio":
            mt="2.4G (событие подтверждено)" if s["mode_confirmed"] else "2.4G (последний известный)"
        else:
            mt="неизвестен; ждём HID-событие"
        et="—"
        if radio_fresh:
            et=f"{s['radio_exact']}% · {rd.astimezone().strftime('%d.%m %H:%M')}"
        elif s["exact"] is not None:
            d=parse_dt(s["exact_time"]); et=f"{s['exact']}% · {d.astimezone().strftime('%d.%m %H:%M') if d else '?'}"
        self.vars["battery"].set(btxt); self.vars["mode"].set(mt); self.vars["exact"].set(et)
        self.vars["rate"].set(f"{s['rate']:.2f}%/ч · образцов: {s['samples']}"); self.vars["usb"].set("найден VID_10D6/PID_B011" if s["usb"] else "не найден")
        self.vars["probe"].set("HID RX + точный GetBattVal")
        err=s["error"]
        if err:
            self.vars["status"].set("Ошибка Windows: "+err)
        elif s["radio_error"] and not radio_fresh:
            self.vars["status"].set("Ожидание ответа гарнитуры через донгл")
        else:
            self.vars["status"].set("OK")
        self.icon.icon=tray_image(level,exact_live); self.icon.title=f"DP-HS-1015 · {'?' if level is None else str(int(round(level)))+'%'} · {mt}"; self.notify(level)
        if self.m.running:self.root.after(1000,self.ui_tick)
    def exit(self):
        self.m.close()
        try:self.icon.stop()
        except Exception:pass
        self.root.destroy()
    def run(self):self.root.mainloop()


def app_icon(level=None, exact=False):
    pix=QPixmap(64,64); pix.fill(Qt.transparent)
    p=QPainter(pix); p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#102235")); p.setPen(QPen(QColor("#2b91ff"),3)); p.drawRoundedRect(3,3,58,58,14,14)
    p.setPen(QColor("#f4f8ff")); p.setFont(QFont("Segoe UI",18 if level is None or level>=10 else 20,QFont.Bold))
    p.drawText(pix.rect(),Qt.AlignCenter,"?" if level is None else str(int(round(level))))
    if exact:p.setPen(Qt.NoPen);p.setBrush(QColor("#42ec82"));p.drawEllipse(48,48,10,10)
    p.end(); return QIcon(pix)


class UiBackend(QObject):
    changed=Signal(); requestShow=Signal(); requestHide=Signal(); notification=Signal(str);headsetConnected=Signal()

    def __init__(self,monitor,background=False):
        super().__init__(); self.m=monitor; self._view={}; self._autostart=autostart_enabled()
        self.background=background
        self._history_hours=1;self._history_cache=[];self._history_loaded_at=0.0
        self._last_connected=None
        # Refresh an existing Run entry after moving from the old one-file EXE
        # to the fast Qt onedir layout.
        if self._autostart:
            try:set_autostart(True)
            except Exception as e:log(f"autostart path migration failed: {e!r}")
        self.update()

    def _get(self,key,default=None):return self._view.get(key,default)

    @Property(int,notify=changed)
    def batteryValue(self):return self._get("level",-1)
    @Property(str,notify=changed)
    def batteryState(self):return self._get("battery_state","Нет данных")
    @Property(str,notify=changed)
    def batteryDetail(self):return self._get("battery_detail","ожидание точного замера")
    @Property(bool,notify=changed)
    def connected(self):return self._get("connected",False)
    @Property(bool,notify=changed)
    def exactFresh(self):return self._get("exact_fresh",False)
    @Property(bool,notify=changed)
    def statusOk(self):return self._get("status_ok",False)
    @Property(str,notify=changed)
    def statusShort(self):return self._get("status_short","инициализация")
    @Property(str,notify=changed)
    def modeValue(self):return self._get("mode_value","—")
    @Property(str,notify=changed)
    def modeDetail(self):return self._get("mode_detail","ждём HID-событие")
    @Property(str,notify=changed)
    def exactValue(self):return self._get("exact_value","—")
    @Property(str,notify=changed)
    def exactDetail(self):return self._get("exact_detail","точных замеров ещё нет")
    @Property(str,notify=changed)
    def rateValue(self):return self._get("rate_value","Сбор данных…")
    @Property(str,notify=changed)
    def rateDetail(self):return self._get("rate_detail","нужно 30–60 минут")
    @Property(str,notify=changed)
    def usbValue(self):return "Найден" if self._get("usb_present",False) else "Не найден"
    @Property('QVariantList',notify=changed)
    def historyPoints(self):return self._get("history",[])
    @Property(int,notify=changed)
    def historyRangeHours(self):return self._history_hours
    @Property(bool,notify=changed)
    def autostart(self):return self._autostart

    @Slot()
    def windowReady(self):
        if not self.background:self.requestShow.emit()
    @Slot()
    def hideWindow(self):self.requestHide.emit()
    @Slot()
    def showWindow(self):self.requestShow.emit()
    @Slot()
    def refreshNow(self):threading.Thread(target=self.m.refresh,daemon=True,name="Manual refresh").start()
    @Slot(int)
    def setHistoryHours(self,hours):
        if hours not in (1,12,24,72):return
        self._history_hours=hours;self._history_cache=self.m.history_points(hours)
        self._history_loaded_at=time.monotonic();self._view["history"]=self._history_cache;self.changed.emit()
    @Slot()
    def exactNow(self):
        def work():
            _ok,msg=self.m.force_sync(); self.notification.emit(msg)
        threading.Thread(target=work,daemon=True,name="Exact battery now").start()
    @Slot()
    def openDiagnostics(self):
        DATA_DIR.mkdir(parents=True,exist_ok=True)
        if not DIAG_PATH.exists():DIAG_PATH.write_text("No diagnostics yet.\n",encoding="utf-8")
        os.startfile(DIAG_PATH)
    @Slot(bool)
    def setAutostart(self,enabled):
        try:set_autostart(enabled);self._autostart=enabled;self.changed.emit()
        except Exception as e:self.notification.emit(f"Не удалось изменить автозапуск: {e}")
    @Slot()
    def process_hid_events(self):
        try:
            while True:
                event=self.m.q.get_nowait()
                if event[0]=="hid":self.m.on_hid(event[1],event[2])
        except queue.Empty:pass
    @Slot()
    def update(self):
        s=self.m.snap();connected=s["headset_connected"]
        connection_became_live=self._last_connected is False and connected
        self._last_connected=connected
        if time.monotonic()-self._history_loaded_at>=5:
            self._history_cache=self.m.history_points(self._history_hours);self._history_loaded_at=time.monotonic()
        bt_live=connected and s["bt_connected"] and s["live_bt"] and s["cache"] is not None
        rd=parse_dt(s["radio_exact_time"]); radio_fresh=connected and s["radio_exact"] is not None and rd is not None and (now_utc()-rd).total_seconds()<=DONGLE_POLL_SECONDS*2
        exact_fresh=bool(bt_live or radio_fresh)
        if not connected:level=-1;battery_detail="гарнитура не отвечает"
        elif bt_live:level=int(s["cache"]);battery_detail="точно, через Bluetooth"
        elif radio_fresh:level=int(s["radio_exact"]);battery_detail="точно, через 2.4G-донгл"
        elif s["estimate"] is not None:level=int(round(s["estimate"]));battery_detail="оценка по последнему точному замеру"
        elif s["cache"] is not None:level=int(s["cache"]);battery_detail="последний BT-кэш, не текущий"
        else:level=-1;battery_detail="ожидание точного замера"
        if not connected:battery_state="Отключено"
        elif s["charging"]:battery_state="Заряжается";battery_detail="устойчивый рост заряда · "+battery_detail
        else:battery_state="Полностью заряжено" if level>=98 else ("Низкий заряд" if 0<=level<=20 else ("Заряд гарнитуры" if level>=0 else "Нет данных"))
        if s["mode"]=="bluetooth":mode_value="Bluetooth";mode_detail="событие подтверждено" if connected and s["mode_confirmed"] else "последний известный"
        elif s["mode"]=="radio":mode_value="2.4G";mode_detail="событие подтверждено" if connected and s["mode_confirmed"] else "последний известный"
        else:mode_value="—";mode_detail="ждём HID-событие"
        exact_level=s["radio_exact"] if radio_fresh else s["exact"]
        exact_dt=rd if radio_fresh else parse_dt(s["exact_time"])
        exact_value="—" if exact_level is None else f"{int(exact_level)}%"
        exact_detail="точных замеров ещё нет" if exact_dt is None else exact_dt.astimezone().strftime("%d.%m.%Y · %H:%M")
        status_ok=connected and not s["error"] and not (s["radio_error"] and not radio_fresh)
        status_short="гарнитура отключена" if not connected else ("идёт зарядка" if s["charging"] else ("все системы в норме" if status_ok else "ошибка опроса"))
        rate_value="—" if not connected else ("Заряжается" if s["charging"] else (f"{s['rate']:.2f}% / ч" if s["samples"] else "Сбор данных…"))
        rate_detail="нет активного соединения" if not connected else ("расход заморожен до нового цикла разряда" if s["charging"] else (f"окно 30–60 мин · оценок: {s['samples']}" if s["samples"] else "нужно 30–60 минут точных данных"))
        self._view=dict(level=level,battery_state=battery_state,battery_detail=battery_detail,connected=connected,usb_present=bool(s["usb"]),exact_fresh=exact_fresh,
                        status_ok=status_ok,status_short=status_short,mode_value=mode_value,mode_detail=mode_detail,exact_value=exact_value,exact_detail=exact_detail,
                        rate_value=rate_value,rate_detail=rate_detail,history=self._history_cache)
        self.changed.emit()
        if connection_became_live:self.headsetConnected.emit()
        if level>=0 and not s["charging"]:
            threshold=5 if level<=5 else (10 if level<=10 else (20 if level<=20 else None))
            if threshold is not None and self.m.s.notified!=threshold:
                self.m.s.notified=threshold;save_state(self.m.s);self.notification.emit(f"DP-HS-1015: заряд около {level}%")


class ModernApp:
    def __init__(self):
        self.background="--background" in sys.argv
        self.qt=QApplication([arg for arg in sys.argv if arg!="--background"]);self.qt.setQuitOnLastWindowClosed(False);self.qt.setApplicationName(DISPLAY_NAME)
        self.m=Monitor();self.backend=UiBackend(self.m,self.background);self.engine=QQmlApplicationEngine();self.engine.rootContext().setContextProperty("backend",self.backend)
        self.engine.load(QUrl.fromLocalFile(str(resource_path("Main.qml"))))
        if not self.engine.rootObjects():raise RuntimeError("Main.qml could not be loaded")
        self.window=self.engine.rootObjects()[0];self.tray=QSystemTrayIcon(app_icon(),self.qt);self.tray.setToolTip(DISPLAY_NAME)
        menu=QMenu();open_action=QAction("Открыть",menu);refresh_action=QAction("Обновить",menu);diag_action=QAction("Диагностика",menu);exit_action=QAction("Выход",menu)
        open_action.triggered.connect(self.backend.showWindow);refresh_action.triggered.connect(self.backend.refreshNow);diag_action.triggered.connect(self.backend.openDiagnostics);exit_action.triggered.connect(self.qt.quit)
        menu.addAction(open_action);menu.addAction(refresh_action);menu.addAction(diag_action);menu.addSeparator();menu.addAction(exit_action);self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason:self.backend.showWindow() if reason==QSystemTrayIcon.DoubleClick else None)
        self.backend.requestShow.connect(self._show);self.backend.requestHide.connect(self.window.hide);self.backend.headsetConnected.connect(self._show);self.backend.notification.connect(lambda msg:self.tray.showMessage(DISPLAY_NAME,msg,QSystemTrayIcon.Information,4000))
        self.tray.show();self.timer=QTimer();self.timer.timeout.connect(self._tick);self.timer.start(1000)
        self.event_timer=QTimer();self.event_timer.timeout.connect(self.backend.process_hid_events);self.event_timer.start(100)
        self.qt.aboutToQuit.connect(self.m.close);threading.Thread(target=self._poll,daemon=True,name="Battery poll").start()
        if not self.background:QTimer.singleShot(0,self._show)

    def _show(self):self.window.showNormal();self.window.raise_();self.window.requestActivate()
    def _poll(self):
        while self.m.running:self.m.refresh();time.sleep(10)
    def _tick(self):
        self.backend.update();level=self.backend.batteryValue;self.tray.setIcon(app_icon(None if level<0 else level,self.backend.exactFresh));self.tray.setToolTip(f"DP-HS-1015 · {'?' if level<0 else str(level)+'%'} · {self.backend.modeValue}")
    def run(self):return self.qt.exec()


def main():
    try:
        DATA_DIR.mkdir(parents=True,exist_ok=True); log(f"=== start {DISPLAY_NAME} ==="); return ModernApp().run()
    except Exception:
        t=traceback.format_exc(); log("FATAL\n"+t)
        print(t,file=sys.stderr)
        return 1

if __name__=="__main__": raise SystemExit(main())
