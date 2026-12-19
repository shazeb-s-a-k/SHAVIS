"""
System Monitor — background metric checks with voice alert support.
Zero subprocess calls on all platforms — uses ctypes (NVML / PDH / AMD ADL) /
psutil / WMI only so desktop PCs (AMD, Intel, NVIDIA) and laptops both work.
"""
import ctypes
import platform
import re
import threading
import time

import psutil

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"

DEFAULT_THRESHOLDS = {
    "cpu":  90.0,
    "ram":  90.0,
    "temp": 85.0,
    "gpu":  95.0,
}

_COOLDOWN   = 300
_CPU_STREAK = 3

# ── NVML DLL cache (Windows: nvml.dll, Linux/macOS: libnvidia-ml) ───────────
_nvml_lib: object = None
_nvml_ok:  object = None   # None=untested  True=works  False=unavailable
_probe_lock = threading.Lock()


def _init_nvml():
    """Load and initialize NVML once; returns module/handle or None."""
    global _nvml_lib, _nvml_ok
    if _nvml_ok is False:
        return None
    try:
        if _nvml_lib is None:
            if _OS == "Windows":
                candidates = ("nvml", r"C:\Windows\System32\nvml.dll")
                _load = ctypes.WinDLL
            else:
                candidates = (
                    "libnvidia-ml.so.1",
                    "libnvidia-ml.so",
                    "libnvidia-ml.dylib",
                )
                _load = ctypes.CDLL
            for name in candidates:
                try:
                    lib = _load(name)
                    lib.nvmlInit_v2()
                    _nvml_lib = lib
                    break
                except Exception:
                    continue
        if _nvml_lib is None:
            _nvml_ok = False
            return None
        _nvml_ok = True
        return _nvml_lib
    except Exception:
        _nvml_ok = False
        return None


def _nvml_gpu() -> float:
    """NVIDIA GPU utilisation % via NVML — zero subprocess on all platforms."""
    try:
        import warnings
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=FutureWarning)
            import pynvml  # type: ignore
        pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        return float(pynvml.nvmlDeviceGetUtilizationRates(h).gpu)
    except Exception:
        pass

    lib = _init_nvml()
    if lib is None:
        return -1.0
    try:
        class _Util(ctypes.Structure):
            _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]
        dev = ctypes.c_void_p()
        lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
        u = _Util()
        lib.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(u))
        return float(u.gpu)
    except Exception:
        return -1.0


def _nvml_temp() -> float:
    """NVIDIA GPU core temperature (°C) via NVML, or -1.0."""
    lib = _init_nvml()
    if lib is None:
        return -1.0
    try:
        dev = ctypes.c_void_p()
        lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
        t = ctypes.c_uint(0)
        # NVML_TEMPERATURE_GPU = 0
        if lib.nvmlDeviceGetTemperature(dev, 0, ctypes.byref(t)) == 0:
            val = float(t.value)
            if 5.0 <= val <= 115.0:
                return val
    except Exception:
        pass
    return -1.0


# ── Windows PDH Performance Counters (AMD / Intel / NVIDIA + Thermal Zones) ─
class _WindowsPdhProbe:
    """Cached pure-ctypes reader for Windows GPU Engine %, Thermal Zone °C, & Disk Active %."""

    def __init__(self) -> None:
        self._init_attempted = False
        self._ok = False
        self._pdh = None
        self._hq = None
        self._hc_gpu = None
        self._hc_tmp = None
        self._hc_disk = None
        self._primed = False
        self._wintypes = None
        self._item_cls = None
        self._val_cls = None

    def _ensure_init(self) -> bool:
        if _OS != "Windows":
            return False
        if self._init_attempted:
            return self._ok
        self._init_attempted = True
        try:
            from ctypes import wintypes

            class _FmtVal(ctypes.Structure):
                _fields_ = [
                    ("CStatus", wintypes.DWORD),
                    ("_pad", ctypes.c_uint32),
                    ("doubleValue", ctypes.c_double),
                ]

            class _FmtItem(ctypes.Structure):
                _fields_ = [
                    ("szName", wintypes.LPWSTR),
                    ("FmtValue", _FmtVal),
                ]

            pdh = ctypes.WinDLL("pdh.dll")
            hq = wintypes.HANDLE()
            if pdh.PdhOpenQueryW(None, None, ctypes.byref(hq)) != 0:
                return False

            hc_gpu = wintypes.HANDLE()
            has_gpu = pdh.PdhAddEnglishCounterW(
                hq, r"\GPU Engine(*)\Utilization Percentage", None, ctypes.byref(hc_gpu)
            ) == 0
            hc_tmp = wintypes.HANDLE()
            has_tmp = pdh.PdhAddEnglishCounterW(
                hq, r"\Thermal Zone Information(*)\Temperature", None, ctypes.byref(hc_tmp)
            ) == 0
            hc_disk = wintypes.HANDLE()
            has_disk = pdh.PdhAddEnglishCounterW(
                hq, r"\PhysicalDisk(_Total)\% Disk Time", None, ctypes.byref(hc_disk)
            ) == 0
            if not has_gpu and not has_tmp and not has_disk:
                pdh.PdhCloseQuery(hq)
                return False

            pdh.PdhCollectQueryData(hq)
            self._pdh = pdh
            self._hq = hq
            self._hc_gpu = hc_gpu if has_gpu else None
            self._hc_tmp = hc_tmp if has_tmp else None
            self._hc_disk = hc_disk if has_disk else None
            self._wintypes = wintypes
            self._item_cls = _FmtItem
            self._val_cls = _FmtVal
            self._ok = True
            return True
        except Exception:
            self._ok = False
            return False

    def _read_scalar(self, hc) -> float:
        if not hc or not self._pdh or not self._val_cls:
            return -1.0
        try:
            val = self._val_cls()
            # PDH_FMT_DOUBLE = 0x00000200
            if self._pdh.PdhGetFormattedCounterValue(hc, 0x00000200, None, ctypes.byref(val)) == 0:
                if val.CStatus == 0:
                    return float(val.doubleValue)
        except Exception:
            pass
        return -1.0

    def _read_array(self, hc) -> list[tuple[str, float]]:
        if not hc or not self._pdh:
            return []
        wt = self._wintypes
        buf_sz = wt.DWORD(0)
        cnt = wt.DWORD(0)
        # PDH_FMT_DOUBLE = 0x00000200
        self._pdh.PdhGetFormattedCounterArrayW(
            hc, 0x00000200, ctypes.byref(buf_sz), ctypes.byref(cnt), None
        )
        if buf_sz.value == 0:
            return []
        buf = ctypes.create_string_buffer(buf_sz.value)
        rc = self._pdh.PdhGetFormattedCounterArrayW(
            hc, 0x00000200, ctypes.byref(buf_sz), ctypes.byref(cnt), buf
        )
        if rc != 0:
            return []
        arr = ctypes.cast(buf, ctypes.POINTER(self._item_cls))
        out = []
        for i in range(cnt.value):
            if arr[i].FmtValue.CStatus == 0:
                out.append((arr[i].szName or "", float(arr[i].FmtValue.doubleValue)))
        return out

    def sample(self) -> tuple[float, float, float]:
        """Return (gpu_percent, thermal_zone_c, disk_active_percent); unavailable = -1.0."""
        if not self._ensure_init():
            return -1.0, -1.0, -1.0
        try:
            if not self._primed:
                time.sleep(0.06)
                self._primed = True
            if self._pdh.PdhCollectQueryData(self._hq) != 0:
                return -1.0, -1.0, -1.0

            gpu = -1.0
            if self._hc_gpu is not None:
                items = self._read_array(self._hc_gpu)
                if items:
                    by_eng: dict[tuple[str, str], float] = {}
                    for name, val in items:
                        m = re.search(r"luid_(0x[0-9a-fA-F_]+).*?engtype_([^_\\]+)", name)
                        key = (m.group(1), m.group(2)) if m else ("default", "3D")
                        by_eng[key] = by_eng.get(key, 0.0) + max(0.0, val)
                    gpu = min(100.0, max(by_eng.values())) if by_eng else 0.0

            tmp = -1.0
            if self._hc_tmp is not None:
                t_items = self._read_array(self._hc_tmp)
                cands = []
                for _, raw in t_items:
                    c = (raw / 10.0 - 273.15) if raw > 1000.0 else ((raw - 273.15) if raw > 180.0 else raw)
                    if 5.0 <= c <= 115.0:
                        cands.append(c)
                if cands:
                    tmp = max(cands)

            disk = -1.0
            if self._hc_disk is not None:
                raw_d = self._read_scalar(self._hc_disk)
                if raw_d >= 0.0:
                    disk = max(0.0, min(100.0, raw_d))

            return gpu, tmp, disk
        except Exception:
            return -1.0, -1.0, -1.0


_pdh_probe = _WindowsPdhProbe()
_pdh_cache_t = 0.0
_pdh_cache_vals = (-1.0, -1.0, -1.0)


def _sample_pdh_all() -> tuple[float, float, float]:
    global _pdh_cache_t, _pdh_cache_vals
    if _OS != "Windows":
        return -1.0, -1.0, -1.0
    with _probe_lock:
        now = time.monotonic()
        if (now - _pdh_cache_t) < 1.5 and _pdh_cache_t > 0.0:
            return _pdh_cache_vals
        _pdh_cache_vals = _pdh_probe.sample()
        _pdh_cache_t = now
        return _pdh_cache_vals


def _sample_pdh() -> tuple[float, float]:
    gpu, tmp, _ = _sample_pdh_all()
    return gpu, tmp


# ── AMD ADL (atiadlxx.dll) reader for Radeon GPU Temp & Activity ─────────────
class _AmdAdlProbe:
    """Cached ctypes reader for AMD Radeon GPUs (PMLog + Overdrive fallbacks)."""

    def __init__(self) -> None:
        self._init_attempted = False
        self._ok = False
        self._adl = None
        self._ctx = None
        self._adapter_indices: list[int] = []
        self._malloc_ref = None
        self._keep = []

    def _ensure_init(self) -> bool:
        if _OS != "Windows":
            return False
        if self._init_attempted:
            return self._ok
        self._init_attempted = True
        try:
            adl = ctypes.CDLL("atiadlxx.dll")
            malloc_cb_t = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_int)

            @malloc_cb_t
            def _malloc_cb(sz):
                buf = ctypes.create_string_buffer(sz)
                self._keep.append(buf)
                if len(self._keep) > 64:
                    self._keep = self._keep[-32:]
                return ctypes.addressof(buf)

            ctx = ctypes.c_void_p()
            if adl.ADL2_Main_Control_Create(_malloc_cb, 1, ctypes.byref(ctx)) != 0:
                return False

            num = ctypes.c_int(0)
            if adl.ADL2_Adapter_NumberOfAdapters_Get(ctx, ctypes.byref(num)) != 0 or num.value <= 0:
                adl.ADL2_Main_Control_Destroy(ctx)
                return False

            class _AdapterInfo(ctypes.Structure):
                _fields_ = [
                    ("iSize", ctypes.c_int),
                    ("iAdapterIndex", ctypes.c_int),
                    ("strUDID", ctypes.c_char * 256),
                    ("iBusNumber", ctypes.c_int),
                    ("iDeviceNumber", ctypes.c_int),
                    ("iFunctionNumber", ctypes.c_int),
                    ("iVendorID", ctypes.c_int),
                    ("strAdapterName", ctypes.c_char * 256),
                    ("strDisplayName", ctypes.c_char * 256),
                    ("iPresent", ctypes.c_int),
                    ("iExist", ctypes.c_int),
                    ("strDriverPath", ctypes.c_char * 256),
                    ("strDriverPathExt", ctypes.c_char * 256),
                    ("strPNPString", ctypes.c_char * 256),
                    ("iOSDisplayIndex", ctypes.c_int),
                ]

            infos = (_AdapterInfo * num.value)()
            if adl.ADL2_Adapter_AdapterInfo_Get(ctx, infos, ctypes.sizeof(infos)) != 0:
                adl.ADL2_Main_Control_Destroy(ctx)
                return False

            seen_bus = set()
            idxs = []
            for a in infos:
                if a.iPresent and (a.iVendorID == 1002 or "radeon" in a.strAdapterName.decode(errors="ignore").lower() or "amd" in a.strAdapterName.decode(errors="ignore").lower()):
                    bkey = (a.iBusNumber, a.iDeviceNumber, a.iFunctionNumber)
                    if bkey not in seen_bus:
                        seen_bus.add(bkey)
                        idxs.append(int(a.iAdapterIndex))
            if not idxs:
                idxs = [int(infos[0].iAdapterIndex)]

            self._malloc_ref = _malloc_cb
            self._adl = adl
            self._ctx = ctx
            self._adapter_indices = idxs
            self._ok = True
            return True
        except Exception:
            self._ok = False
            return False

    def read(self) -> tuple[float, float]:
        """Return (gpu_activity_pct, edge_temp_c) via AMD ADL, or (-1.0, -1.0)."""
        if not self._ensure_init():
            return -1.0, -1.0
        gpu = -1.0
        tmp = -1.0
        try:
            class _Sensor(ctypes.Structure):
                _fields_ = [("supported", ctypes.c_int), ("value", ctypes.c_int)]

            class _PMLog(ctypes.Structure):
                _fields_ = [("iSize", ctypes.c_int), ("sensors", _Sensor * 256)]

            for idx in self._adapter_indices:
                if hasattr(self._adl, "ADL2_New_QueryPMLogData_Get"):
                    pm = _PMLog(iSize=ctypes.sizeof(_PMLog))
                    if self._adl.ADL2_New_QueryPMLogData_Get(self._ctx, idx, ctypes.byref(pm)) == 0:
                        # Sensor 8 = Edge Temp (°C), 27 = Junction Temp (°C), 14 = GFX Activity (%)
                        for sid in (8, 27):
                            if pm.sensors[sid].supported and 5 <= pm.sensors[sid].value <= 115:
                                tmp = float(pm.sensors[sid].value)
                                break
                        if pm.sensors[14].supported and 0 <= pm.sensors[14].value <= 100:
                            gpu = float(pm.sensors[14].value)
                if tmp < 0 and hasattr(self._adl, "ADL2_Overdrive5_Temperature_Get"):
                    class _T5(ctypes.Structure):
                        _fields_ = [("iSize", ctypes.c_int), ("iTemperature", ctypes.c_int)]
                    t5 = _T5(iSize=ctypes.sizeof(_T5))
                    if self._adl.ADL2_Overdrive5_Temperature_Get(self._ctx, idx, 0, ctypes.byref(t5)) == 0:
                        c = t5.iTemperature / 1000.0
                        if 5.0 <= c <= 115.0:
                            tmp = c
                if gpu < 0 and hasattr(self._adl, "ADL2_Overdrive5_CurrentActivity_Get"):
                    class _Act(ctypes.Structure):
                        _fields_ = [
                            ("iSize", ctypes.c_int), ("iEngineClock", ctypes.c_int), ("iMemoryClock", ctypes.c_int),
                            ("iVddc", ctypes.c_int), ("iActivityPercent", ctypes.c_int), ("iCurrentPerformanceLevel", ctypes.c_int),
                            ("iCurrentBusSpeed", ctypes.c_int), ("iCurrentBusLanes", ctypes.c_int), ("iMaximumBusLanes", ctypes.c_int),
                            ("iReserved", ctypes.c_int),
                        ]
                    act = _Act(iSize=ctypes.sizeof(_Act))
                    if self._adl.ADL2_Overdrive5_CurrentActivity_Get(self._ctx, idx, ctypes.byref(act)) == 0:
                        if 0 <= act.iActivityPercent <= 100:
                            gpu = float(act.iActivityPercent)
                if gpu >= 0 and tmp >= 0:
                    break
        except Exception:
            pass
        return gpu, tmp


_adl_probe = _AmdAdlProbe()
_wmi_temp_failed: dict[str, bool] = {}


def _get_wmi_temp_windows() -> float:
    """Query WMI thermal zones / LHM / OHM cleanly on worker threads."""
    if _OS != "Windows":
        return -1.0
    if all(_wmi_temp_failed.get(ns) for ns in ("root/wmi", "root/LibreHardwareMonitor", "root/OpenHardwareMonitor")):
        return -1.0
    coinit = False
    try:
        try:
            import pythoncom  # type: ignore
            pythoncom.CoInitialize()
            coinit = True
        except Exception:
            pass
        import wmi  # type: ignore

        if not _wmi_temp_failed.get("root/wmi"):
            try:
                w = wmi.WMI(namespace="root/wmi")
                tz = w.MSAcpi_ThermalZoneTemperature()
                if tz:
                    c = (tz[0].CurrentTemperature / 10.0) - 273.15
                    if 5.0 <= c <= 115.0:
                        return c
            except Exception:
                _wmi_temp_failed["root/wmi"] = True

        for ns in ("root/LibreHardwareMonitor", "root/OpenHardwareMonitor"):
            if _wmi_temp_failed.get(ns):
                continue
            try:
                w = wmi.WMI(namespace=ns)
                sensors = w.Sensor(SensorType="Temperature")
                cpu_vals = [float(s.Value) for s in sensors if "cpu" in (s.Name or "").lower() and 5.0 <= float(s.Value) <= 115.0]
                if cpu_vals:
                    return max(cpu_vals)
                any_vals = [float(s.Value) for s in sensors if 5.0 <= float(s.Value) <= 115.0]
                if any_vals:
                    return max(any_vals)
            except Exception:
                _wmi_temp_failed[ns] = True
    except Exception:
        pass
    finally:
        if coinit:
            try:
                import pythoncom  # type: ignore
                pythoncom.CoUninitialize()
            except Exception:
                pass
    return -1.0


def get_gpu_usage() -> float:
    """Return GPU utilization percentage (0.0–100.0) across NVIDIA/AMD/Intel, or -1.0."""
    nv = _nvml_gpu()
    if nv >= 0.0:
        return nv
    if _OS == "Windows":
        pdh_gpu, _ = _sample_pdh()
        if pdh_gpu >= 0.0:
            return pdh_gpu
        adl_gpu, _ = _adl_probe.read()
        if adl_gpu >= 0.0:
            return adl_gpu
    return -1.0


def get_temp_c() -> float:
    """Return CPU/system/GPU hardware temperature in °C across desktops and laptops, or -1.0."""
    try:
        temps = psutil.sensors_temperatures()
        for name in ["coretemp", "k10temp", "cpu_thermal", "acpitz",
                     "cpu-thermal", "zenpower", "it8688"]:
            if name in temps and temps[name]:
                return float(temps[name][0].current)
        for entries in temps.values():
            if entries:
                return float(entries[0].current)
    except Exception:
        pass

    if _OS == "Windows":
        _, pdh_tmp = _sample_pdh()
        if pdh_tmp >= 0.0:
            return pdh_tmp
        wmi_tmp = _get_wmi_temp_windows()
        if wmi_tmp >= 0.0:
            return wmi_tmp
        _, adl_tmp = _adl_probe.read()
        if adl_tmp >= 0.0:
            return adl_tmp
        nv_tmp = _nvml_temp()
        if nv_tmp >= 0.0:
            return nv_tmp
    else:
        nv_tmp = _nvml_temp()
        if nv_tmp >= 0.0:
            return nv_tmp

    return -1.0


_disk_io_prev = None
_disk_io_prev_t = 0.0
_disk_io_lock = threading.Lock()


def get_disk_usage() -> float:
    """Return real-time disk I/O active utilization % (0.0–100.0, matching Task Manager)."""
    if _OS == "Windows":
        _, _, pdh_disk = _sample_pdh_all()
        if pdh_disk >= 0.0:
            return pdh_disk

    global _disk_io_prev, _disk_io_prev_t
    try:
        cur = psutil.disk_io_counters()
        if cur is None:
            return -1.0
        now = time.monotonic()
        with _disk_io_lock:
            prev, prev_t = _disk_io_prev, _disk_io_prev_t
            _disk_io_prev, _disk_io_prev_t = cur, now
        if prev is None or (now - prev_t) <= 0.05:
            return 0.0
        dt_ms = (now - prev_t) * 1000.0
        if hasattr(cur, "busy_time") and hasattr(prev, "busy_time"):
            d_busy = max(0.0, float(cur.busy_time - prev.busy_time))
            return max(0.0, min(100.0, (d_busy / dt_ms) * 100.0))
        d_rw = max(0.0, float((cur.read_time - prev.read_time) + (cur.write_time - prev.write_time)))
        return max(0.0, min(100.0, (d_rw / dt_ms) * 100.0))
    except Exception:
        return -1.0


def _get_gpu_usage() -> float:
    return get_gpu_usage()


def _get_cpu_temp() -> float:
    return get_temp_c()


def get_system_status() -> dict:
    """Snapshot of current system metrics for the system_status tool."""
    cpu  = psutil.cpu_percent(interval=0.2)
    ram  = psutil.virtual_memory()
    temp = get_temp_c()
    gpu  = get_gpu_usage()
    disk = get_disk_usage()

    boot_time   = psutil.boot_time()
    uptime_secs = time.time() - boot_time
    uptime_h    = int(uptime_secs // 3600)
    uptime_m    = int((uptime_secs % 3600) // 60)

    return {
        "cpu_percent":     round(cpu, 1),
        "ram_percent":     round(ram.percent, 1),
        "ram_used_gb":     round(ram.used   / 1024 ** 3, 1),
        "ram_total_gb":    round(ram.total  / 1024 ** 3, 1),
        "cpu_temp_c":      round(temp, 1) if temp > 0 else None,
        "gpu_percent":     round(gpu,  1) if gpu  >= 0 else None,
        "disk_io_percent": round(disk, 1) if disk >= 0 else None,
        "uptime":          f"{uptime_h}h {uptime_m}m",
        "process_count":   len(psutil.pids()),
    }


class SystemMonitor:
    """
    Stateful monitor — cooldown state persists across session reconnections.
    Call check() periodically; returns a [SYSTEM_ALERT] string or None.
    """

    def __init__(self, thresholds: dict | None = None):
        self.thresholds   = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
        self._last_alert: dict[str, float] = {}
        self._cpu_streak  = 0

    def _can_alert(self, key: str) -> bool:
        return (time.monotonic() - self._last_alert.get(key, 0)) > _COOLDOWN

    def _record(self, key: str):
        self._last_alert[key] = time.monotonic()

    def check(self) -> str | None:
        try:
            cpu  = psutil.cpu_percent(interval=None)
            ram  = psutil.virtual_memory().percent
            temp = _get_cpu_temp()
            gpu  = _get_gpu_usage()
        except Exception:
            return None

        alerts: list[str] = []

        if cpu >= self.thresholds["cpu"]:
            self._cpu_streak += 1
            if self._cpu_streak >= _CPU_STREAK and self._can_alert("cpu"):
                alerts.append(
                    f"[SYSTEM_ALERT] CPU usage has been critically high ({cpu:.0f}%) "
                    "for several seconds. Warn the user in their language and suggest "
                    "closing heavy applications."
                )
                self._record("cpu")
                self._cpu_streak = 0
        else:
            self._cpu_streak = 0

        if ram >= self.thresholds["ram"] and self._can_alert("ram"):
            alerts.append(
                f"[SYSTEM_ALERT] RAM is at {ram:.0f}% — nearly exhausted. "
                "Warn the user in their language and suggest freeing memory."
            )
            self._record("ram")

        if temp > 0 and temp >= self.thresholds["temp"] and self._can_alert("temp"):
            alerts.append(
                f"[SYSTEM_ALERT] CPU temperature is {temp:.0f}°C — above the safe limit. "
                "Warn the user in their language and advise reducing system load "
                "or checking cooling."
            )
            self._record("temp")

        if gpu >= 0 and gpu >= self.thresholds["gpu"] and self._can_alert("gpu"):
            alerts.append(
                f"[SYSTEM_ALERT] GPU load is at {gpu:.0f}%. "
                "Briefly inform the user in their language."
            )
            self._record("gpu")

        return " ".join(alerts) if alerts else None
