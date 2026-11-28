from __future__ import annotations

import ctypes, json, os, queue, sqlite3, subprocess, sys, threading, time, traceback, uuid, winreg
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
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

APP_NAME = "DPHS1015Tool"
APP_VERSION = "0.2.1"
DISPLAY_NAME = "DP-HS-1015 Monitor"
VID, PID = 0x10D6, 0xB011
BATTERY_KEY = "{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2"
BT_DEVICE_NAME = "DP-HS-1015"
HFP_SERVICE_UUID16 = 0x111E
DONGLE_POLL_SECONDS = 60.0          # cadence while the dongle answers
DONGLE_RETRY_SECONDS = 20.0         # one quick probe while it stays silent
DONGLE_IDLE_SECONDS = 90.0          # after the dongle reported the link as down
EXACT_FRESH_SECONDS = 150.0         # an exact reading counts as current this long
LINK_RESTORE_SECONDS = 5 * 60       # trust a persisted link state after a quick restart
LOG_MAX_BYTES = 2 * 1024 * 1024
TYPICAL_RATE_DAYS = 90              # history used for the usual drain rate
TYPICAL_SESSION_GAP_SECONDS = 600   # a longer pause starts a new session
TYPICAL_MIN_HOURS = 3.0             # total discharge time needed to trust it
TYPICAL_REFRESH_SECONDS = 6 * 3600
RATE_WINDOW_MIN_SECONDS = 30 * 60
RATE_WINDOW_MAX_SECONDS = 60 * 60
RATE_MIN_POINTS = 8
RATE_NOISE_FLOOR = 1.0
DB_PERIODIC_SECONDS = 5 * 60.0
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
LOG_LOCK = threading.Lock()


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


def typical_drain_rate(db_path=None, days=TYPICAL_RATE_DAYS, reference_time=None):
    """Usual %/hour over past 2.4G discharge sessions, or None with too little history.

    A session is a run of exact readings without long pauses.  Sessions that
    are short, flat or rising (charging) are skipped; the rest are combined as
    total percent dropped over total hours, so long sessions weigh more.
    """
    end = reference_time or now_utc(); start = end - timedelta(days=days)
    with DB_IO_LOCK, closing(sqlite3.connect(db_path or MEASUREMENTS_DB_PATH, timeout=5)) as db:
        rows = db.execute(
            "SELECT recorded_at,battery_level FROM battery_measurements "
            "WHERE is_exact=1 AND is_valid=1 AND battery_level IS NOT NULL AND source LIKE 'radio-%' "
            "AND recorded_at>=? ORDER BY recorded_at", (start.isoformat(),)).fetchall()
    sessions = []
    for stamp, level in rows:
        moment = parse_dt(stamp)
        if moment is None: continue
        if sessions and (moment - sessions[-1][-1][0]).total_seconds() <= TYPICAL_SESSION_GAP_SECONDS:
            sessions[-1].append((moment, float(level)))
        else:
            sessions.append([(moment, float(level))])
    dropped = hours_total = 0.0
    for session in sessions:
        hours = (session[-1][0] - session[0][0]).total_seconds() / 3600
        if hours < 0.5 or len(session) < RATE_MIN_POINTS: continue
        edge = max(2, min(6, len(session) // 4))
        drop = median(v for _, v in session[:edge]) - median(v for _, v in session[-edge:])
        if drop < 1 or not 0.5 <= drop / hours <= 20: continue
        dropped += drop; hours_total += hours
    return dropped / hours_total if hours_total >= TYPICAL_MIN_HOURS else None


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
    line = f"[{datetime.now().isoformat(timespec='seconds')}] {msg}\n"
    with LOG_LOCK:
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            # Keep one previous file so the log cannot grow without bound.
            if DIAG_PATH.exists() and DIAG_PATH.stat().st_size > LOG_MAX_BYTES:
                DIAG_PATH.replace(DIAG_PATH.with_name("diagnostics.old.log"))
        except OSError:
            pass
        try:
            with DIAG_PATH.open("a", encoding="utf-8") as f:
                f.write(line)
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



class _DevPropKey(ctypes.Structure):
    _fields_ = [("fmtid", ctypes.c_ubyte * 16), ("pid", wintypes.ULONG)]


def _devpropkey(guid: str, pid: int):
    key = _DevPropKey(); key.pid = pid
    ctypes.memmove(key.fmtid, uuid.UUID(guid).bytes_le, 16)
    return key


_DEVPKEY_NAME = ("b725f130-47ef-101a-a5f1-02608c9eebac", 10)
_DEVPKEY_FRIENDLY_NAME = ("a45c254e-df1c-4efd-8020-67d146a850e0", 14)
_CM_FILTER_ENUMERATOR, _CM_FILTER_PRESENT = 0x1, 0x100


def _devnode_property(cm, devinst, key, size=512):
    """Return (type, raw bytes) of a device-node property, or None."""
    prop = _devpropkey(*key); kind = wintypes.ULONG(); length = wintypes.ULONG(size)
    buf = (ctypes.c_ubyte * size)()
    if cm.CM_Get_DevNode_PropertyW(devinst, ctypes.byref(prop), ctypes.byref(kind), buf, ctypes.byref(length), 0):
        return None
    return kind.value, bytes(buf[:length.value])


def query_bt_battery():
    """Read the battery percent Windows keeps for the Hands-Free AG node.

    Uses the configuration manager directly; spawning PowerShell every few
    seconds was slow enough to time out whenever the PC was busy.
    """
    cm = ctypes.WinDLL("cfgmgr32", use_last_error=True)
    flags = _CM_FILTER_ENUMERATOR | _CM_FILTER_PRESENT
    size = wintypes.ULONG()
    if cm.CM_Get_Device_ID_List_SizeW(ctypes.byref(size), "BTHENUM", flags) or size.value < 2:
        return None
    ids = ctypes.create_unicode_buffer(size.value)
    if cm.CM_Get_Device_ID_ListW("BTHENUM", ids, size.value, flags):
        return None
    wanted = f"{BT_DEVICE_NAME} Hands-Free AG".casefold(); found = []
    for device_id in ids[:size.value].split("\x00"):
        if "{0000111E-" not in device_id.upper():
            continue
        devinst = wintypes.DWORD()
        if cm.CM_Locate_DevNodeW(ctypes.byref(devinst), device_id, 0):
            continue
        for key in (_DEVPKEY_NAME, _DEVPKEY_FRIENDLY_NAME):
            value = _devnode_property(cm, devinst, key)
            if value and value[1].decode("utf-16-le", "replace").rstrip("\x00").casefold() == wanted:
                found.append(devinst.value); break
    if len(found) != 1:
        return None
    guid, _, pid = BATTERY_KEY.partition(" ")
    value = _devnode_property(cm, wintypes.DWORD(found[0]), (guid.strip("{}"), int(pid)), 16)
    if not value or not value[1]:
        return None
    level = int.from_bytes(value[1][:4], "little")
    return level if 0 <= level <= 100 else None


def dongle_present():
    try: return bool(hid.enumerate(VID, PID))
    except Exception: return False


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
        values.sort(); return values[len(values)//2]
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
    radio_link: Optional[bool] = None
    seen_time: Optional[str] = None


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
    """Passive listener for the dongle's vendor HID collections; it sends nothing.

    Handles are opened again whenever the dongle re-enumerates (replug, sleep
    and resume), so link reports keep arriving for as long as the app runs.
    """
    VENDOR_PAGES = (0xFF90, 0xFF82)
    RESCAN_SECONDS = 5.0

    def __init__(self, q):
        super().__init__(daemon=True, name="DPHS passive HID")
        self.q, self.stop_evt, self.devs = q, threading.Event(), {}
        self.present = False; self.scanned = False; self.failed = set()

    def stop(self): self.stop_evt.set()

    def _drop(self, path):
        _, d = self.devs.pop(path, (None, None))
        if d is not None:
            try: d.close()
            except Exception: pass

    def _rescan(self):
        try: infos = {i["path"]: i for i in hid.enumerate(VID, PID)}
        except Exception as e:
            log(f"HID enumerate failed: {e!r}"); return
        present = bool(infos)
        if present != self.present or not self.scanned:
            log("USB dongle " + ("found" if present else "not found"))
            self.present = present; self.q.put(("usb", present))
        self.scanned = True
        for path in [p for p in self.devs if p not in infos]: self._drop(path)
        self.failed &= set(infos)
        for path, info in infos.items():
            up = int(info.get("usage_page") or 0)
            if path in self.devs or up not in self.VENDOR_PAGES: continue
            try:
                d = hid.device(); d.open_path(path); d.set_nonblocking(1)
                self.devs[path] = (info, d); self.failed.discard(path)
                log(f"HID opened usage_page=0x{up:04X}")
            except Exception as e:
                if path not in self.failed: log(f"HID open failed for usage_page=0x{up:04X}: {e!r}")
                self.failed.add(path)

    def run(self):
        next_scan = 0.0
        while not self.stop_evt.is_set():
            now = time.monotonic()
            if now >= next_scan:
                self._rescan(); next_scan = now + self.RESCAN_SECONDS
            for path, (info, d) in list(self.devs.items()):
                try:
                    up = int(info.get("usage_page") or 0)
                    if up == 0xFF90:
                        if not FF90_IO_LOCK.acquire(blocking=False):
                            continue
                        try: r = d.read(64)
                        finally: FF90_IO_LOCK.release()
                    else:
                        r = d.read(64)
                    if r:
                        raw = bytes(r)
                        if not (up == 0xFF90 and len(raw) > 1 and raw[1] == 0x65):
                            log(f"HID RX up=0x{up:04X}, report=0x{raw[0]:02X}, command=0x{raw[1] if len(raw) > 1 else 0:02X}, bytes={len(raw)}")
                        self.q.put(("hid", up, raw))
                except Exception as e:
                    # The handle is dead (device re-enumerated); the next rescan reopens it.
                    log(f"HID read failed, reopening: {e!r}"); self._drop(path); next_scan = 0.0
            time.sleep(.02)
        for path in list(self.devs): self._drop(path)


class Monitor:
    """Tracks where the headset is reachable and what its charge is.

    The dongle reports link changes (55 6B: 0 = headset linked, 1 = link lost),
    and that report is the connection truth for 2.4G.  It answers GetBattVal
    only while no audio stream is open on its playback endpoint (even a silent
    stream blocks it), so a silent dongle means "no fresh reading", never
    "disconnected".
    """
    def __init__(self):
        self.s=load_state(); self.lock=threading.RLock(); self.q=queue.Queue()
        if self.s.rate_version < 2:
            self.s.drain_rate=1.5; self.s.samples=0; self.s.rate_version=2; save_state(self.s)
        self.usb=False; self.cache=None; self.error=None; self.running=True; self.bt_connected=False
        self.radio_exact=None; self.radio_exact_time=None; self.radio_error=None
        self.radio_lock=threading.Lock(); self.radio_last_attempt=0.0
        self.radio_silent_since=None; self.radio_misses=0
        self.last_db_write_monotonic=0.0; self.last_periodic_kind=None; self.last_seen_save=0.0
        try:init_measurements_db()
        except Exception as e:log(f"measurements DB init failed: {e!r}")
        self.exact_history=deque(maxlen=180)
        self.calibration_history=deque(maxlen=180);self.charge_history=deque(maxlen=30);self.trend_key=None
        self._load_exact_history()
        self.typical_rate=None; self.typical_loaded_at=0.0; self._load_typical_rate()
        recover_hfp_service_if_needed()
        if self.s.mode not in ("bluetooth","radio"): self.s.mode="unknown"
        self.radio_link=self._restored_radio_link()
        self.headset_connected=self.radio_link is True
        self.live_bt=False
        self.probe=Probe(self.q); self.probe.start()

    def _load_typical_rate(self):
        self.typical_loaded_at=time.monotonic()
        try:self.typical_rate=typical_drain_rate()
        except Exception as e:log(f"usual drain rate unavailable: {e!r}")

    def working_rate(self):
        """Drain rate to use now: this session's once measured, else the usual one."""
        with self.lock:
            if self.s.samples or not self.typical_rate:return self.s.drain_rate
            return self.typical_rate

    def _restored_radio_link(self):
        """Link changes are only reported as they happen, so the saved link
        state is reused only when the app was restarted within a few minutes."""
        seen=parse_dt(self.s.seen_time)
        if seen is None:
            # State written by 0.1.0: the last link report is kept in mode/mode_source,
            # and the file itself was rewritten every few seconds while the app ran.
            try:seen=datetime.fromtimestamp(STATE_PATH.stat().st_mtime,timezone.utc)
            except OSError:seen=None
            link=(self.s.mode=="radio") if self.s.mode_source=="hid-event" else None
        else:
            link=self.s.radio_link
        age=None if seen is None else (now_utc()-seen).total_seconds()
        return link if age is not None and 0<=age<=LINK_RESTORE_SECONDS else None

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
        with self.lock:
            estimate=self.estimate();cache=self.cache;last_exact=parse_dt(self.s.last_exact_time)
            age=None if last_exact is None else max(0,(now_utc()-last_exact).total_seconds())
            if not self.headset_connected:level=None;kind="unavailable";source="connection-monitor"
            elif estimate is not None:level=estimate;kind="estimate";source="drain-model"
            elif cache is not None:level=cache;kind="cached";source="windows-cache"
            else:level=None;kind="unavailable";source="monitor"
            # One row per state change, plus a slow heartbeat while connected.
            due=time.monotonic()-self.last_db_write_monotonic>=DB_PERIODIC_SECONDS
            if kind==self.last_periodic_kind and (kind=="unavailable" or not due):return
            self.last_periodic_kind=kind
            metadata={"last_exact_age_seconds":age,"usb_present":self.usb,"headset_connected":self.headset_connected,
                      "bt_connected":self.bt_connected,"radio_link":self.radio_link,"charging":self.s.charging,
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
        with self.lock:
            self.s.seen_time=iso_now(); save_state(self.s)

    def _reset_charging(self):
        self.s.charging=False;self.s.charging_since=None;self.s.charging_peak=None

    def _set_radio_link(self, up, source):
        """Record the 2.4G link state.  Call with ``self.lock`` held."""
        changed=self.radio_link is not up
        self.radio_link=up; self.s.radio_link=up
        if up:
            self.s.mode="radio"; self.s.mode_time=iso_now(); self.s.mode_source=source
            self.live_bt=False; self.headset_connected=True
        else:
            self.radio_exact=self.radio_exact_time=None; self.radio_error=None
            self.radio_silent_since=None; self.radio_misses=0
            self.headset_connected=bool(self.bt_connected)
            if not self.headset_connected: self._reset_charging()
        save_state(self.s)
        return changed

    def _radio_reading(self, level, source):
        """A GetBattVal reply: an exact level and proof that the link is up."""
        level=int(level); stamp=iso_now()
        with self.lock:
            silent=self.radio_misses; same=self.radio_exact==level
            self.radio_exact=level; self.radio_exact_time=stamp; self.radio_error=None
            self.radio_silent_since=None; self.radio_misses=0
            new_link=self._set_radio_link(True,"radio-dongle")
        if silent or new_link or not same:
            log(f"Dongle battery {level}%"+(f" after {silent} unanswered queries" if silent else ""))
        self.record_exact(level,source)

    def on_usb(self, present):
        with self.lock:
            self.usb=bool(present)
            if not present and self.radio_link is not None: self._set_radio_link(None,"usb-removed")
        threading.Thread(target=self.refresh, daemon=True, name="USB change refresh").start()

    def on_hid(self, up, raw):
        if up!=0xFF90 or len(raw)<4 or raw[0]!=0x55: return
        if raw[1]==0x65 and raw[2]==1 and 0<=raw[3]<=100:
            self._radio_reading(raw[3],"radio-dongle")
            return
        # Link report from this dongle: 55 6B <state> <headset address> <name>.
        # State 0 arrives when the headset links to the dongle, 1 when the link drops.
        if raw[1]==0x6B and len(raw)>=19:
            link_up=raw[2]==0
            with self.lock:
                self._set_radio_link(link_up,"hid-event")
            log("Dongle reports the headset link is "+("up" if link_up else "down"))
            self._write_measurement("mode-event",self.estimate(),"hid-event",False,{"hid_usage_page":hex(up),"radio_link":link_up})
            if link_up:
                threading.Thread(target=lambda:self.refresh_radio_battery(force=True), daemon=True, name="2.4G dongle battery sync").start()
            else:
                threading.Thread(target=self.refresh, daemon=True, name="Link down refresh").start()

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
            return max(0.,self.s.last_exact_level-self.working_rate()*h)

    def refresh(self):
        usb=self.probe.present if self.probe.scanned else dongle_present()
        error=None
        try:bt_connected=query_bt_connected()
        except Exception as e:bt_connected=False;error=f"Bluetooth: {e}"
        try:cache=query_bt_battery()
        except Exception as e:cache=None;error=error or f"Windows: {e}"
        record_bt=False
        with self.lock:
            if error and error!=self.error:log(f"Windows query failed: {error}")
            self.usb=usb;self.bt_connected=bt_connected;self.cache=cache;self.error=error
            if cache is not None:
                self.s.last_cache=cache; self.s.last_cache_time=iso_now()
            if not usb and self.radio_link is not None:self._set_radio_link(None,"usb-removed")
            if self.radio_link is True:
                self.live_bt=False;self.headset_connected=True
            elif bt_connected:
                self.live_bt=True;self.headset_connected=True
                if self.s.mode!="bluetooth" or self.s.mode_source!="windows-connected":
                    self.s.mode="bluetooth";self.s.mode_time=iso_now();self.s.mode_source="windows-connected"
                record_bt=cache is not None
            else:
                self.live_bt=False
                if self.headset_connected:
                    self.headset_connected=False;self._reset_charging()
            if time.monotonic()-self.last_seen_save>=60:
                self.last_seen_save=time.monotonic();self.s.seen_time=iso_now();save_state(self.s)
        if record_bt:self.record_exact(cache,"bluetooth-live")
        if time.monotonic()-self.typical_loaded_at>=TYPICAL_REFRESH_SECONDS:self._load_typical_rate()
        # Keep asking the dongle: a reply is both a reading and proof of the 2.4G link.
        if usb:self.refresh_radio_battery()
        self.record_periodic_state()

    def _radio_fresh(self):
        t=parse_dt(self.radio_exact_time)
        return self.radio_exact is not None and t is not None and (now_utc()-t).total_seconds()<=EXACT_FRESH_SECONDS

    def refresh_radio_battery(self, force=False):
        with self.lock:
            fresh=self._radio_fresh();link=self.radio_link
        interval=DONGLE_POLL_SECONDS if fresh else (DONGLE_IDLE_SECONDS if link is False else DONGLE_RETRY_SECONDS)
        now=time.monotonic()
        if not force and now-self.radio_last_attempt<interval:return None
        if not self.radio_lock.acquire(blocking=False):return None
        self.radio_last_attempt=now
        try:
            # Three samples while the dongle is answering; one cheap probe while it is silent.
            level=query_radio_battery_dongle(samples=3 if (fresh or force) else 1)
            self._radio_reading(level,"radio-dongle")
            return level
        except Exception as e:
            with self.lock:
                self.radio_error=str(e);self.radio_misses+=1;misses=self.radio_misses
                if self.radio_silent_since is None:self.radio_silent_since=iso_now()
            if misses==1 or misses%180==0:log(f"Dongle battery query unanswered (x{misses}): {e!r}")
            return None
        finally:
            self.radio_lock.release()

    def force_sync(self):
        with self.lock:usb=self.usb;link=self.radio_link;bt=self.bt_connected
        if usb and (link is not False or not bt):
            level=self.refresh_radio_battery(force=True)
            if level is not None:return True,f"Точный заряд через донгл: {level}%"
            if link is True:
                return True,"Донгл не отвечает, пока через него идёт звук. Показана оценка, точный замер придёт в паузе."
        self.refresh()
        with self.lock:cache=self.cache;bt=self.bt_connected
        if bt and cache is not None:return True,f"Заряд по данным Windows (Bluetooth): {cache}%"
        return False,"Гарнитура не на связи: нет ответа ни от донгла, ни по Bluetooth."

    def snap(self):
        with self.lock:
            return dict(usb=self.usb,cache=self.cache,error=self.error,radio_error=self.radio_error,mode=self.s.mode,
                        bt_connected=self.bt_connected,headset_connected=self.headset_connected,
                        radio_link=self.radio_link,radio_fresh=self._radio_fresh(),radio_silent_since=self.radio_silent_since,
                        live_bt=self.live_bt,exact=self.s.last_exact_level,
                        exact_time=self.s.last_exact_time,exact_source=self.s.last_exact_source,radio_exact=self.radio_exact,
                        radio_exact_time=self.radio_exact_time,rate=self.s.drain_rate,samples=self.s.samples,estimate=self.estimate(),
                        typical_rate=self.typical_rate,
                        charging=self.s.charging,charging_since=self.s.charging_since,charging_peak=self.s.charging_peak)

    def recent_points(self, limit=10):
        with self.lock:
            return [{"level":level,"time":stamp.astimezone().strftime("%H:%M")} for stamp,level in list(self.exact_history)[-limit:]]

    def history_points(self,hours):
        try:return load_history_points(hours)
        except Exception as e:
            log(f"history DB read failed: {e!r}");return []


def level_color(level):
    if level is None or level < 0: return "#8da8c0"
    if level <= 10: return "#ff5364"
    if level <= 25: return "#ffb648"
    return "#42ec82"


def load_app_icon():
    path = resource_path("app.ico")
    return QIcon(str(path)) if path.exists() else QIcon()


def tray_icon(level=None, exact=False, fallback=None):
    """Tray badge: the charge as a number, or the app icon while there is no reading."""
    if level is None and fallback is not None and not fallback.isNull():
        return fallback
    pix=QPixmap(64,64); pix.fill(Qt.transparent)
    p=QPainter(pix); p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#0d1b2a")); p.setPen(QPen(QColor(level_color(level)),4)); p.drawRoundedRect(3,3,58,58,15,15)
    text="?" if level is None else str(int(round(level)))
    p.setPen(QColor("#f4f8ff")); p.setFont(QFont("Segoe UI",17 if len(text)>2 else 23,QFont.Bold))
    p.drawText(pix.rect(),Qt.AlignCenter,text)
    if exact:p.setPen(QPen(QColor("#0d1b2a"),2));p.setBrush(QColor("#42ec82"));p.drawEllipse(45,45,15,15)
    p.end(); return QIcon(pix)


def time_ago(moment):
    if moment is None: return ""
    seconds=max(0,int((now_utc()-moment).total_seconds()))
    if seconds<60: return "только что"
    if seconds<3600: return f"{seconds//60} мин назад"
    if seconds<86400: return f"{seconds//3600} ч назад"
    return f"{seconds//86400} дн назад"


def clock_label(moment):
    if moment is None: return ""
    local=moment.astimezone()
    return local.strftime("%H:%M") if local.date()==datetime.now().astimezone().date() else local.strftime("%d.%m %H:%M")


def remaining_label(level, rate):
    """Time until empty at the measured drain rate, as short Russian text."""
    hours=level/rate
    if hours<1: return f"≈ {max(5,int(round(hours*60/5)*5))} мин"
    if hours<48: return f"≈ {int(round(hours))} ч"
    return f"≈ {int(round(hours/24))} дн"


def autostart_target():
    """Executable the Run entry points at, or None."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
            value=str(winreg.QueryValueEx(k, APP_NAME)[0])
    except OSError: return None
    return value.split('"')[1] if value.startswith('"') and value.count('"')>=2 else value.split(" ")[0]


def build_view(s, history=()):
    """Turn a Monitor snapshot into the texts and flags the window shows."""
    connected=bool(s["headset_connected"]); link=s["radio_link"]
    radio_fresh=connected and link is True and bool(s["radio_fresh"])
    bt_live=connected and link is not True and s["bt_connected"] and s["cache"] is not None
    exact_fresh=bool(radio_fresh or bt_live)
    exact_dt=parse_dt(s["radio_exact_time"]) if radio_fresh else parse_dt(s["exact_time"])
    exact_level=s["radio_exact"] if radio_fresh else s["exact"]

    if not connected: level=-1; quality="none"; battery_detail="гарнитура не на связи"
    elif radio_fresh: level=int(s["radio_exact"]); quality="exact"; battery_detail="точный замер через донгл 2.4G"
    elif bt_live: level=int(s["cache"]); quality="exact"; battery_detail="по данным Windows через Bluetooth"
    elif s["estimate"] is not None:
        level=int(round(s["estimate"])); quality="estimate"
        battery_detail="оценка по замеру в "+clock_label(exact_dt) if exact_dt else "оценка по последнему замеру"
    elif s["cache"] is not None: level=int(s["cache"]); quality="estimate"; battery_detail="последнее значение Windows"
    else: level=-1; quality="none"; battery_detail="ждём первый замер"

    if not connected: battery_state="Не на связи"
    elif s["charging"]: battery_state="Заряжается"
    elif level<0: battery_state="Нет данных"
    elif level>=98: battery_state="Полный заряд"
    elif level<=10: battery_state="Пора заряжать"
    elif level<=25: battery_state="Низкий заряд"
    else: battery_state="Заряд в норме"

    if not connected: mode_value="—"; mode_detail="гарнитура выключена"
    elif link is True: mode_value="2.4G"; mode_detail="через USB-донгл"
    else: mode_value="Bluetooth"; mode_detail="напрямую с этим компьютером"

    exact_value="—" if exact_level is None else f"{int(exact_level)}%"
    exact_detail="замеров ещё не было" if exact_dt is None else f"{clock_label(exact_dt)}, {time_ago(exact_dt)}"

    usual=s.get("typical_rate")
    full_charge=f"обычно {remaining_label(100,usual)[2:]} на полный заряд" if usual else ""
    if connected and s["charging"]: rate=None; rate_value="—"; rate_detail="на зарядке не считается"
    elif connected and s["samples"]:
        rate=s["rate"]; rate_value=f"{rate:.1f}% в час".replace(".",","); rate_detail=full_charge or "за последний час"
    elif usual:
        rate=usual; rate_value=f"≈ {rate:.1f}% в час".replace(".",","); rate_detail=full_charge
    elif connected: rate=None; rate_value="Считаем…"; rate_detail="нужно 30–60 минут замеров"
    else: rate=None; rate_value="—"; rate_detail="нужна связь с гарнитурой"

    if connected and s["charging"]: remaining_value="—"; remaining_detail="идёт зарядка"
    elif connected and rate and rate>0.05 and level>0:
        remaining_value=remaining_label(level,rate)
        remaining_detail="по расходу за последний час" if s["samples"] else "по обычному расходу"
    elif connected: remaining_value="—"; remaining_detail="появится вместе с расходом"
    else: remaining_value="—"; remaining_detail="нужна связь с гарнитурой"

    if not s["usb"]: dongle_value="Не найден"; dongle_detail="вставьте USB-донгл"; dongle_ok=False
    elif radio_fresh: dongle_value="Отвечает"; dongle_detail="замер "+time_ago(exact_dt); dongle_ok=True
    elif link is True:
        dongle_value="Молчит"; dongle_ok=True
        # The dongle ignores HID queries while an audio stream is open on it.
        dongle_detail="ответит, когда не будет звука"
    elif link is False: dongle_value="Подключён"; dongle_detail="гарнитура не на связи по 2.4G"; dongle_ok=True
    else: dongle_value="Подключён"; dongle_detail="ждём ответ гарнитуры"; dongle_ok=True

    if s["bt_connected"]:
        bt_value="Подключён"; bt_detail="Windows не сообщает заряд" if s["cache"] is None else f"Windows показывает {int(s['cache'])}%"
    else: bt_value="Не подключён"; bt_detail="связи с этим компьютером нет"

    if not connected: status_kind="offline"; status_title="Не на связи"; status_short="гарнитура выключена"
    elif s["charging"]: status_kind="charging"; status_title="Заряжается"; status_short="заряд растёт"
    elif exact_fresh: status_kind="live"; status_title="На связи"; status_short="показан точный замер"
    else: status_kind="estimate"; status_title="На связи"; status_short="показана оценка заряда"

    return dict(level=level,quality=quality,battery_state=battery_state,battery_detail=battery_detail,connected=connected,
                exact_fresh=exact_fresh,charging=bool(s["charging"]),status_kind=status_kind,status_title=status_title,status_short=status_short,
                mode_value=mode_value,mode_detail=mode_detail,exact_value=exact_value,exact_detail=exact_detail,
                rate_value=rate_value,rate_detail=rate_detail,remaining_value=remaining_value,remaining_detail=remaining_detail,
                dongle_value=dongle_value,dongle_detail=dongle_detail,dongle_ok=dongle_ok,bt_value=bt_value,bt_detail=bt_detail,
                bt_ok=bool(s["bt_connected"]),history=list(history))


class UiBackend(QObject):
    changed=Signal(); requestShow=Signal(); requestHide=Signal(); notification=Signal(str);headsetConnected=Signal()
    RECONNECT_QUIET_SECONDS=60

    def __init__(self,monitor,background=False):
        super().__init__(); self.m=monitor; self._view={}; self._autostart=autostart_enabled()
        self.background=background
        self._history_hours=1;self._history_cache=[];self._history_loaded_at=0.0
        self._last_connected=None;self._offline_since=None
        # Repair the Run entry only when its executable no longer exists; a test
        # build started once must not take over autostart from the installed one.
        if self._autostart:
            target=autostart_target()
            if target and not Path(target).exists():
                try:set_autostart(True)
                except Exception as e:log(f"autostart path repair failed: {e!r}")
        self.update()

    @Property('QVariantMap',notify=changed)
    def view(self):return self._view
    @Property(int,notify=changed)
    def historyRangeHours(self):return self._history_hours
    @Property(bool,notify=changed)
    def autostart(self):return self._autostart
    @Property(str,constant=True)
    def iconUrl(self):
        path=resource_path("app.ico");return QUrl.fromLocalFile(str(path)).toString() if path.exists() else ""
    @Property(str,constant=True)
    def heroUrl(self):
        path=resource_path("assets")/"headset.png";return QUrl.fromLocalFile(str(path)).toString() if path.exists() else ""

    @property
    def level(self):return self._view.get("level",-1)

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
        self._history_loaded_at=time.monotonic();self._view=dict(self._view,history=self._history_cache);self.changed.emit()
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
                elif event[0]=="usb":self.m.on_usb(event[1])
        except queue.Empty:pass
    @Slot()
    def update(self):
        s=self.m.snap();connected=s["headset_connected"];now=time.monotonic()
        # Announce a connection only after a real absence, not after a brief link blip.
        if self._last_connected and not connected:self._offline_since=now
        came_back=(self._last_connected is False and connected and
                   (self._offline_since is None or now-self._offline_since>=self.RECONNECT_QUIET_SECONDS))
        self._last_connected=connected
        if now-self._history_loaded_at>=5:
            self._history_cache=self.m.history_points(self._history_hours);self._history_loaded_at=now
        view=build_view(s,self._history_cache)
        if view!=self._view:
            self._view=view;self.changed.emit()
        if came_back:self.headsetConnected.emit()
        level=view["level"]
        if level>=0 and not s["charging"]:
            threshold=5 if level<=5 else (10 if level<=10 else (20 if level<=20 else None))
            if threshold is not None and self.m.s.notified!=threshold:
                self.m.s.notified=threshold;save_state(self.m.s);self.notification.emit(f"DP-HS-1015: заряд около {level}%")


class ModernApp:
    INSTANCE_NAME=APP_NAME+"-instance"

    def __init__(self):
        self.background="--background" in sys.argv
        try:ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DPHS1015Tool.Monitor")
        except Exception:pass
        self.qt=QApplication([arg for arg in sys.argv if arg!="--background"]);self.qt.setQuitOnLastWindowClosed(False);self.qt.setApplicationName(DISPLAY_NAME)
        self.icon=load_app_icon();self.qt.setWindowIcon(self.icon)
        self.duplicate=not self._claim_instance()
        if self.duplicate:return
        self.m=Monitor();self.backend=UiBackend(self.m,self.background);self.engine=QQmlApplicationEngine();self.engine.rootContext().setContextProperty("backend",self.backend)
        self.engine.load(QUrl.fromLocalFile(str(resource_path("Main.qml"))))
        if not self.engine.rootObjects():raise RuntimeError("Main.qml could not be loaded")
        self.window=self.engine.rootObjects()[0];self.window.setIcon(self.icon)
        self.tray=QSystemTrayIcon(tray_icon(None,False,self.icon),self.qt);self.tray.setToolTip(DISPLAY_NAME)
        menu=QMenu();open_action=QAction("Открыть",menu);refresh_action=QAction("Обновить",menu);diag_action=QAction("Журнал диагностики",menu);exit_action=QAction("Выход",menu)
        open_action.triggered.connect(self.backend.showWindow);refresh_action.triggered.connect(self.backend.refreshNow);diag_action.triggered.connect(self.backend.openDiagnostics);exit_action.triggered.connect(self.qt.quit)
        menu.addAction(open_action);menu.addAction(refresh_action);menu.addAction(diag_action);menu.addSeparator();menu.addAction(exit_action);self.tray.setContextMenu(menu);self.menu=menu
        self.tray.activated.connect(lambda reason:self.backend.showWindow() if reason in (QSystemTrayIcon.DoubleClick,QSystemTrayIcon.Trigger) else None)
        self.backend.requestShow.connect(self._show);self.backend.requestHide.connect(self.window.hide);self.backend.headsetConnected.connect(self._show);self.backend.notification.connect(lambda msg:self.tray.showMessage(DISPLAY_NAME,msg,self.icon,5000))
        self.tray.show();self.timer=QTimer();self.timer.timeout.connect(self._tick);self.timer.start(1000)
        self.event_timer=QTimer();self.event_timer.timeout.connect(self.backend.process_hid_events);self.event_timer.start(100)
        self.qt.aboutToQuit.connect(self.m.close);threading.Thread(target=self._poll,daemon=True,name="Battery poll").start()
        if not self.background:QTimer.singleShot(0,self._show)

    def _claim_instance(self):
        """One monitor per user: a second start only brings the first window forward."""
        peer=QLocalSocket();peer.connectToServer(self.INSTANCE_NAME)
        if peer.waitForConnected(500):
            if not self.background:
                peer.write(b"show");peer.waitForBytesWritten(500)
            peer.disconnectFromServer();return False
        QLocalServer.removeServer(self.INSTANCE_NAME)
        self.server=QLocalServer();self.server.newConnection.connect(self._on_peer)
        if not self.server.listen(self.INSTANCE_NAME):log(f"single-instance server failed: {self.server.errorString()}")
        return True

    def _on_peer(self):
        peer=self.server.nextPendingConnection()
        if peer is None:return
        def read():
            if bytes(peer.readAll().data()).startswith(b"show"):self.backend.showWindow()
        peer.readyRead.connect(read);peer.disconnected.connect(peer.deleteLater)

    def _show(self):self.window.showNormal();self.window.raise_();self.window.requestActivate()
    def _poll(self):
        while self.m.running:
            try:self.m.refresh()
            except Exception as e:log(f"refresh failed: {e!r}")
            time.sleep(10)
    def _tick(self):
        self.backend.update();view=self.backend.view;level=view["level"]
        self.tray.setIcon(tray_icon(None if level<0 else level,view["exact_fresh"],self.icon))
        charge="нет данных" if level<0 else f"{level}%"+(" (оценка)" if view["quality"]=="estimate" else "")
        self.tray.setToolTip(f"DP-HS-1015: {charge}\n{view['status_title']}, {view['mode_value']}" if view["connected"] else "DP-HS-1015: не на связи")
    def run(self):return self.qt.exec()


def main():
    try:
        DATA_DIR.mkdir(parents=True,exist_ok=True)
        app=ModernApp()
        if app.duplicate: return 0
        log(f"=== start {DISPLAY_NAME} {APP_VERSION} ==="); return app.run()
    except Exception:
        t=traceback.format_exc(); log("FATAL\n"+t)
        print(t,file=sys.stderr)
        return 1

if __name__=="__main__": raise SystemExit(main())
