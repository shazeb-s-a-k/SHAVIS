from __future__ import annotations

import json
import math
import os
import platform
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

if platform.system() == "Windows":
    _WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
else:
    _WIN_HIDE: dict = {}

from PyQt6.QtCore import (
    QEasingCurve, QLineF, QMimeData, QObject, QParallelAnimationGroup, QPointF,
    QPropertyAnimation, QRect, QRectF, QSize, QSizeF, Qt, QTimer, QUrl, pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush, QColor, QConicalGradient, QDragEnterEvent, QDropEvent, QFont,
    QFontDatabase, QIcon, QKeySequence, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QPolygonF, QRadialGradient, QShortcut,
)
try:
    from PyQt6.QtWebEngineWidgets import QWebEngineView
except ImportError:
    pass

from PyQt6.QtCore import QPoint
from PyQt6.QtWidgets import (
    QCheckBox, QGraphicsDropShadowEffect,
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMainWindow, QPushButton, QScrollArea, QSizePolicy, QSlider, QSplitter,
    QGraphicsScene, QGraphicsView, QGraphicsPixmapItem, QInputDialog,
    QStackedWidget, QTextEdit, QVBoxLayout, QWidget, QProgressBar,
)

from gui.theme import (
    C, apply_ui_accent, current_palette, retheme_all_widgets, qcol,
    HoloAvatar, HAVE_VIDEO, QAudioOutput, QMediaPlayer, QGraphicsVideoItem,
    DEFAULT_UI_COLOR, APP_VERSION, APP_PROTOCOL,
    _DEFAULT_W, _DEFAULT_H, _MIN_W, _MIN_H, _OS,
)
from gui.style import blend, chamfer, px_font, scroll_css, with_alpha
from gui.look import LOOK, AppearanceOverlay, HudRoot, connector
from gui.widgets_lviii import (
    AppTiles, FrameDecor, HoloPanel, RingGauge, RoutineRow, Sparkline, TaskRow,
)
from gui.lock_screen import LockScreen
from gui.providers_panel import ProvidersOverlay
try:
    from gui.reactor import Reactor3D
except Exception:
    Reactor3D = None

_LEFT_W  = 252
_RIGHT_W = 374


from core.paths import api_keys_file, config_dir, data_dir, ensure_migrated, resource


def _base_dir() -> Path:
    return data_dir()


def _resource_dir() -> Path:
    return resource()


ensure_migrated()
BASE_DIR   = _base_dir()
CONFIG_DIR = config_dir()
API_FILE   = api_keys_file()


def _read_full_config() -> dict:
    """Read api_keys.json config dict. Returns {} on any error."""
    try:
        return json.loads(API_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


_APP_USER_MODEL_ID = "ShazebAnwarKhan.SHAVIS.Assistant.1"


def _apply_windows_app_id() -> None:
    """Register an explicit AppUserModelID before QApplication so Windows taskbar uses SHAVIS icon."""
    if platform.system() != "Windows":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(_APP_USER_MODEL_ID)
    except Exception:
        pass


def _ensure_shavis_icon_path() -> Path | None:
    """Locate shavis.ico across config/resource roots, generating it if missing."""
    candidates = [
        CONFIG_DIR / "shavis.ico",
        _resource_dir() / "config" / "shavis.ico",
        BASE_DIR / "config" / "shavis.ico",
    ]
    for p in candidates:
        try:
            if p.exists() and p.stat().st_size > 100:
                return p
        except Exception:
            pass
    target = CONFIG_DIR / "shavis.ico"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if MainWindow._build_shavis_icon(target) and target.exists():
            return target
    except Exception:
        pass
    return None


def _apply_win32_window_icon(win: QMainWindow, ico_path: Path | None) -> None:
    """Bind multi-res small & big HICON handles on Windows so taskbar/titlebar render sharply."""
    if platform.system() != "Windows" or ico_path is None or not ico_path.exists():
        return
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.LoadImageW.argtypes = [
            wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
            ctypes.c_int, ctypes.c_int, wintypes.UINT,
        ]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.SendMessageW.argtypes = [
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
        ]
        user32.SendMessageW.restype = ctypes.c_ssize_t

        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG   = 1
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010

        hwnd = int(win.winId())
        h_small = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        h_big   = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 256, 256, LR_LOADFROMFILE)
        win._win32_hicons = [h for h in (h_small, h_big) if h]
        if h_small:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_small)
        if h_big:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_big)
        set_cls = getattr(user32, "SetClassLongPtrW", None)
        if set_cls is not None:
            set_cls.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            set_cls.restype  = ctypes.c_void_p
            if h_big:
                set_cls(hwnd, -14, h_big)
            if h_small:
                set_cls(hwnd, -34, h_small)
    except Exception:
        pass




class _SysMetrics:
    def __init__(self):
        self.cpu  = 0.0
        self.mem  = 0.0
        self.net  = 0.0
        self.gpu  = -1.0
        self.tmp  = -1.0
        self.disk = -1.0
        self._lock = threading.Lock()
        self._last_net = psutil.net_io_counters()
        self._last_net_t = time.time()
        self._running = True
        self._slow_tick = 0            # 0 -> first _update() probes gpu/temp immediately
        t = threading.Thread(target=self._loop, daemon=True)
        t.start()

    def _loop(self):
        while self._running:
            try:
                self._update()
            except Exception:
                pass
            time.sleep(2.0)

    def _update(self):
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory().percent

        nc  = psutil.net_io_counters()
        now = time.time()
        dt  = now - self._last_net_t
        if dt > 0:
            sent = (nc.bytes_sent - self._last_net.bytes_sent) / dt
            recv = (nc.bytes_recv - self._last_net.bytes_recv) / dt
            net  = (sent + recv) / (1024 * 1024)
        else:
            net = 0.0
        self._last_net   = nc
        self._last_net_t = now

        # Refresh GPU & temp every 2nd cycle (~4s), Disk I/O every cycle (~2s).
        disk = self._get_disk()
        self._slow_tick = (self._slow_tick + 1) % 2
        if self._slow_tick == 1:
            gpu = self._get_gpu()
            tmp = self._get_temp()
        else:
            gpu = self.gpu
            tmp = self.tmp

        with self._lock:
            self.cpu  = cpu
            self.mem  = mem
            self.net  = net
            self.gpu  = gpu
            self.tmp  = tmp
            self.disk = disk

    def _get_disk(self) -> float:
        try:
            from actions.system_monitor import get_disk_usage
            return float(get_disk_usage())
        except Exception:
            return -1.0

    def _get_gpu(self) -> float:
        try:
            from actions.system_monitor import get_gpu_usage
            return float(get_gpu_usage())
        except Exception:
            return -1.0

    def _get_temp(self) -> float:
        try:
            from actions.system_monitor import get_temp_c
            return float(get_temp_c())
        except Exception:
            return -1.0

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "cpu":  self.cpu,
                "mem":  self.mem,
                "net":  self.net,
                "gpu":  self.gpu,
                "tmp":  self.tmp,
                "disk": self.disk,
            }


_metrics = _SysMetrics()

class HudCanvas(QWidget):
    def __init__(self, face_path: str, assistant_name: str = "S.H.A.V.I.S.", parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMinimumSize(300, 300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.muted    = False
        self.speaking = False
        self.state    = "INITIALISING"
        self._assistant_name = assistant_name

        # The holographic head that fills the HUD. If it could not be imported
        # we fall back to the old glowing core so the panel is never empty.
        self._avatar = None
        if HoloAvatar is not None:
            try:
                self._avatar = HoloAvatar()
            except Exception:
                self._avatar = None
        self.avatar_view = None
        self._avatar_loaded = False
        try:
            res_dir = _resource_dir()
            html_path = res_dir / "core" / "avatar_viewer.html"
            glb_candidates = [
                res_dir / "core" / "my avatar final.glb",
                res_dir / "models" / "my avatar final.glb",
                BASE_DIR / "core" / "my avatar final.glb",
                BASE_DIR / "models" / "my avatar final.glb",
                BASE_DIR.parent / "Avatar" / "my avatar final.glb",
                Path(__file__).resolve().parent.parent / "Avatar" / "my avatar final.glb",
                Path("E:/All coding stuff/AI Assistant/Avatar/my avatar final.glb"),
                Path("C:/All coding stuff/AI Assistant/Avatar/my avatar final.glb"),
            ]
            glb_file = next((p for p in glb_candidates if p.is_file()), None)
            if html_path.is_file() and glb_file is not None:
                from PyQt6.QtWebEngineWidgets import QWebEngineView
                from PyQt6.QtWebEngineCore import QWebEngineSettings
                self.avatar_view = QWebEngineView(self)
                settings = self.avatar_view.settings()
                settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
                settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
                self.avatar_view.page().setBackgroundColor(Qt.GlobalColor.transparent)
                glb_url = QUrl.fromLocalFile(str(glb_file.resolve())).toString()

                def _check_avatar_status():
                    view = getattr(self, "avatar_view", None)
                    if view is None:
                        return
                    def _on_status(st):
                        if st == "loaded":
                            self._avatar_loaded = True
                        elif st == "error":
                            print("WebGL avatar failed to load GLB; falling back to HoloAvatar.")
                            if self.avatar_view is not None:
                                self.avatar_view.hide()
                                self.avatar_view.deleteLater()
                                self.avatar_view = None
                            self._avatar_loaded = False
                            self.update()
                        else:
                            QTimer.singleShot(500, _check_avatar_status)
                    view.page().runJavaScript("window.__avatarStatus || ''", _on_status)

                def on_load(ok=True):
                    if not ok or self.avatar_view is None:
                        if self.avatar_view is not None:
                            self.avatar_view.hide()
                            self.avatar_view.deleteLater()
                            self.avatar_view = None
                        self._avatar_loaded = False
                        self.update()
                        return
                    self.avatar_view.page().runJavaScript(f"loadModel({json.dumps(glb_url)});")
                    QTimer.singleShot(300, _check_avatar_status)

                self.avatar_view.loadFinished.connect(on_load)
                self.avatar_view.load(QUrl.fromLocalFile(str(html_path.resolve())))
                self.avatar_view.show()
        except Exception as e:
            print("WebEngine init failed:", e)
            self.avatar_view = None

        # Which centrepiece to draw. Read once here and changed live by the
        # settings toggle; the avatar object is kept either way so switching
        # back is instant and costs no reload.
        try:
            from memory.config_manager import get_hud_style
            self.hud_style = get_hud_style()
        except Exception:
            self.hud_style = "face"
        self._core_phase = 0.0

        self._tick       = 0
        self._scale      = 1.0
        self._tgt_scale  = 1.0
        self._halo       = 55.0
        self._tgt_halo   = 55.0
        self._last_t     = time.time()
        self._step_t     = time.time()
        self._blink      = True
        self._blink_tick = 0

        # Rescaled-face cache: the smooth rescale is expensive, so we keep the
        # last result and only rebuild it when the (quantised) size changes.

        # Static grid-dot layer, pre-rendered once per size/theme into a pixmap
        # so paintEvent blits it in one call instead of thousands of drawPoint()s.
        self._grid_cache: QPixmap | None = None
        self._grid_key = None
        # Repaint throttle counter (idle frames drop to ~20 Hz — see _step()).
        self._paint_tick = 0

        # Live audio reactivity: _live_amp is written from the audio threads
        # (0.0–1.0), _amp_disp is the smoothed value the paint code reads.
        self._live_amp  = 0.0
        self._amp_disp  = 0.0
        self._visemes = None
        self._vis_i = None
        self._base_scale = 1.0
        self._base_halo  = 55.0
        self._last_js_state_key = None

        # Mark LVIII centerpiece & living HUD state
        self._reactor = Reactor3D() if Reactor3D is not None else None
        self._ro = (0.0, 0.0, "")
        self._lines: list[list[QPointF]] = []
        self._boot_t0: float | None = None
        self._mphase = 0.0
        self._par = [0.0, 0.0]
        self._par_t = [0.0, 0.0]
        rnd_m = random.Random(58)
        self._motes = [(rnd_m.random(), rnd_m.random(), rnd_m.uniform(0.3, 1.1),
                        rnd_m.uniform(0.8, 2.0), rnd_m.uniform(0, 6.28),
                        rnd_m.random() < 0.25) for _ in range(28)]
        self.setMouseTracking(True)

        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._tmr.start(16)

    def mouseMoveEvent(self, e):
        W, H = max(1, self.width()), max(1, self.height())
        if LOOK.get("parallax", True) and LOOK.motion > 0:
            self._par_t = [(e.position().x() / W - 0.5) * 2.0,
                           (e.position().y() / H - 0.5) * 2.0]
        else:
            self._par_t = [0.0, 0.0]
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self._par_t = [0.0, 0.0]
        super().leaveEvent(e)

    def glance(self, dx: float, dy: float, hold: float = 1.1) -> None:
        try:
            self._win.hud.glance(dx, dy, hold)
        except Exception:
            pass

    def show_video(self, source: str, title: str = "", muted: bool = True, audio_source: str = "") -> None:
        self._win._video_open_sig.emit(str(source or ""), str(title or ""), bool(muted), str(audio_source or ""))

    def show_image(self, path: str, title: str = "") -> None:
        self._win._image_open_sig.emit(str(path or ""), str(title or ""))

    def close_video(self) -> None:
        self._win._video_close_sig.emit()

    def stop_video(self) -> None:
        self._win._video_close_sig.emit()

    def video_is_playing(self) -> bool:
        return bool(getattr(self._win, "_video_on", False))

    def video_state(self) -> dict:
        w = self._win
        return {
            "playing": bool(getattr(w, "_video_on", False)),
            "kind": getattr(w, "_video_kind", "video"),
            "title": getattr(w, "_video_title_str", ""),
            "paused": bool(getattr(w, "_video_paused", False)),
            "muted": bool(w._video_audio.isMuted()) if getattr(w, "_video_audio", None) else True,
            "position_s": (getattr(w, "_video_pos_ms", 0) or 0) / 1000.0,
            "duration_s": (getattr(w, "_video_dur_ms", 0) or 0) / 1000.0,
        }

    def set_video_muted(self, muted: bool) -> None:
        self._win._video_mute_sig.emit(bool(muted))

    def pause_video(self, paused: bool = True) -> None:
        self._win._video_pause_sig.emit(bool(paused))

    def seek_video(self, seconds: float, relative: bool = False) -> None:
        self._win._video_seek_sig.emit(float(seconds), bool(relative))

    def push_visemes(self, frames, hop: float, at: float) -> None:
        """Thread-safe: hand over a schedule of (level, openness, width) frames.

        The playback thread writes up to 200 ms of audio in one go, so a single
        averaged level would only move the mouth five times a second — enough to
        flap, nowhere near enough to articulate. It instead posts the whole
        slice's worth of 20 ms frames here and `_step()` plays them out against
        the wall clock, in step with the audio going to the speakers.

        `at` is the wall-clock time this batch will *begin to sound*, which the
        caller tracks as a playback cursor. It is not the time of the call, and
        the difference is the whole point: `stream.write` returns once the buffer
        accepts the samples, so consecutive batches are handed over far faster
        than they play. Anchoring each one to "now" made every batch start while
        its predecessor was still sounding, so each schedule replaced the last
        after a couple of frames and the mouth only ever played the opening
        instant of every 200 ms — the reason it did not match the words.

        Successive batches are therefore *appended* into one continuous
        timeline, not swapped in. A paragraph is one schedule; the mouth stops
        falling into a gap at every chunk boundary and having to climb back out.
        """
        try:
            if not frames:
                return
            hop = max(1e-3, float(hop))
            at = float(at)
            new = list(frames)
            cur = self._visemes
            if cur is not None:
                old, t0, ohop = cur
                if abs(ohop - hop) < 1e-6:
                    # Where in the existing timeline does this batch land?
                    i = int(round((at - t0) / hop))
                    if 0 <= i <= len(old) + 8:
                        # Continues (or slightly overlaps) what is already
                        # queued: extend rather than restart. Pad any tiny
                        # silent gap so the schedule remains one continuous
                        # timeline, and trim frames already played.
                        merged = old[:i] + ([(0.0, 0.0, 0.0)] * max(0, i - len(old))) + new
                        played = int((time.time() - t0) / hop) - 2
                        if played > 60:
                            merged = merged[played:]
                            t0 += played * hop
                            if self._vis_i is not None:
                                self._vis_i = max(0, self._vis_i - played)
                        self._visemes = (merged, t0, hop)
                        return
            self._visemes = (new, at, hop)
            self._vis_i = None
        except Exception:
            pass

    def set_audio_level(self, level: float) -> None:
        """Thread-safe entry point for the audio threads. Stores the louder of
        the incoming level and the current value so brief gaps between chunks
        don't make the waveform stutter; _step() decays it back down."""
        try:
            lv = float(level)
        except (TypeError, ValueError):
            return
        if lv < 0.0:
            lv = 0.0
        elif lv > 1.0:
            lv = 1.0
        if lv > self._live_amp:
            self._live_amp = lv

    def _make_grid(self, W: int, H: int) -> QPixmap:
        """Pre-render the static grid-dot background into a transparent pixmap so
        paintEvent can blit it once per frame instead of running a nested
        drawPoint() loop across the whole widget every 16 ms."""
        pm = QPixmap(max(1, W), max(1, H))
        pm.fill(Qt.GlobalColor.transparent)
        gp = QPainter(pm)
        gp.setPen(QPen(qcol(C.PRI_GHO), 1))
        for x in range(0, W, 48):
            for y in range(0, H, 48):
                gp.drawPoint(x, y)
        gp.end()
        return pm

    def _step(self):
        self._tick += 1
        now = time.time()

        # ── Live audio reactivity ────────────────────────────────────────────
        # A viseme schedule, if one is playing, gives both the level and the
        # mouth shape for this exact instant; otherwise fall back to the peak
        # level the audio threads pushed in.
        v_open = v_wide = v_level = None
        v_seq = None
        sched = self._visemes
        if sched is not None:
            frames, t0, hop = sched
            i = int((now - t0) / hop)
            if 0 <= i < len(frames):
                # Hand over *every* frame since the last tick, not just the one
                # under the cursor. This timer runs at 60 Hz but the paint is
                # throttled and the machine may be busy, so a tick can span two
                # or three 20 ms frames — and a consonant closure is only two
                # frames long. Sampling one and discarding the rest is how the
                # closures between words went missing.
                j = self._vis_i if self._vis_i is not None else i
                v_seq = frames[max(0, j):i + 1]
                self._vis_i = max(j, i + 1)
                v_level, v_open, v_wide = frames[i]
                if v_seq:
                    peak = max(f[0] for f in v_seq)
                    if peak > self._live_amp:
                        self._live_amp = peak
            elif i >= len(frames):
                self._visemes = None        # schedule spent
                self._vis_i = None

        # Audio threads push peaks into _live_amp; decay it toward silence so
        # gaps between chunks fade out instead of freezing, then smooth it.
        self._live_amp *= 0.86
        self._amp_disp += (self._live_amp - self._amp_disp) * 0.45
        amp = self._amp_disp

        # The avatar animates off the very same smoothed level the waveform
        # uses — one audio source, so the mouth can never drift out of sync.
        dt = now - self._step_t
        self._step_t = now
        # Integrated, not derived from absolute time: multiplying wall-clock by
        # a rate that changes with state jumps the rings the instant SHAVIS
        # starts talking. Same lesson the head's sway taught.
        dt_c = min(0.10, max(0.0, dt))
        self._core_phase += dt_c
        mk = LOOK.motion
        self._mphase += dt_c * mk
        if self._reactor is not None:
            self._reactor.step(dt_c, bool(self.speaking),
                               self.state in ("THINKING", "PROCESSING"), bool(self.muted))
        try:
            if LOOK.get("parallax", True) and mk > 0 and self.isVisible():
                from PyQt6.QtGui import QCursor
                win = self.window()
                c = win.mapFromGlobal(QCursor.pos())
                tx = max(-1.0, min(1.0, (c.x() - win.width() / 2) / max(1, win.width() / 2)))
                ty = max(-1.0, min(1.0, (c.y() - win.height() / 2) / max(1, win.height() / 2)))
            else:
                tx = ty = 0.0
            for k, t_val in ((0, tx), (1, ty)):
                self._par[k] += (t_val - self._par[k]) * 0.08
        except Exception:
            pass

        vis_active = (sched is not None and v_level is not None)
        eff_speaking = bool(self.speaking or vis_active)

        if self._avatar is not None and self.hud_style == "face":
            self._avatar.step(dt, amp, speaking=eff_speaking,
                              muted=self.muted, state=self.state,
                              v_open=v_open, v_wide=v_wide or 0.0,
                              v_level=v_level, v_seq=v_seq,
                              v_hop=(sched[2] if sched is not None else 0.02))
            if hasattr(self, 'avatar_view') and self.avatar_view and getattr(self, '_avatar_loaded', False):
                if eff_speaking:
                    lvl_drive = float(v_level) if vis_active else float(amp)
                    raw_open = (
                        float(v_open or 0.0) * min(0.85, max(0.32, lvl_drive * 1.85))
                        if (vis_active and lvl_drive > 0.025) else 0.0
                    )
                    amp_fallback = (amp * 0.68) if (not vis_active and self.speaking and amp > 0.05) else 0.0
                    j_val = min(0.82, max(self._avatar._mouth * 1.18, raw_open * 0.78, amp_fallback))
                    w_val = float(
                        v_wide if (vis_active and v_wide is not None)
                        else getattr(self._avatar, '_wide', 0.0)
                    )
                else:
                    j_val = 0.0
                    w_val = 0.0
                b_val = 1.0 if getattr(self, '_blink', False) else 0.0
                state_key = (self.state, eff_speaking, bool(self.muted), round(amp, 1), C.PRI)
                state_changed = (state_key != self._last_js_state_key)
                if (self._tick % 2) == 0 or state_changed:
                    js = f"setMouthShape({j_val:.3f}, {w_val:.3f}, {b_val:.2f});"
                    if state_changed:
                        self._last_js_state_key = state_key
                        js += (
                            f" setAvatarState({json.dumps(self.state)}, {str(eff_speaking).lower()}, "
                            f"{str(bool(self.muted)).lower()}, {amp:.3f}, {json.dumps(C.PRI)});"
                        )
                    self.avatar_view.page().runJavaScript(js)
        else:
            # Fallback core: slow "breathing" base target, lifted by the level.
            if now - self._last_t > (0.12 if self.speaking else 0.5):
                if self.speaking:
                    self._base_scale = 1.03
                    self._base_halo  = 122.0
                elif self.muted:
                    self._base_scale = random.uniform(0.998, 1.002)
                    self._base_halo  = random.uniform(15, 28)
                else:
                    self._base_scale = random.uniform(1.001, 1.008)
                    self._base_halo  = random.uniform(48, 68)
                self._last_t = now

            if self.muted:
                self._tgt_scale, self._tgt_halo = self._base_scale, self._base_halo
            elif self.speaking:
                self._tgt_scale = self._base_scale + amp * 0.13
                self._tgt_halo  = self._base_halo  + amp * 95.0
            else:
                self._tgt_scale = self._base_scale + amp * 0.06
                self._tgt_halo  = self._base_halo  + amp * 75.0

            sp = 0.38 if self.speaking else (0.30 if amp > 0.02 else 0.15)
            self._scale += (self._tgt_scale - self._scale) * sp
            self._halo  += (self._tgt_halo  - self._halo)  * sp

        self._blink_tick += 1
        if self._blink_tick >= 38:
            self._blink = not self._blink
            self._blink_tick = 0
            _blinked = True
        else:
            _blinked = False

        # Repaint throttling — advancing the animation state above is cheap at
        # 60 Hz, but the paint is heavy. Active (speaking, audio, thinking) runs
        # at ~30 Hz, which is the frame rate animation has used for talking
        # characters forever and is indistinguishable here; idle drops to ~20 Hz
        # so a sleeping HUD stops pinning a CPU core. The visuals stay smooth
        # either way because the animation state keeps stepping at 60 Hz.
        self._paint_tick = (self._paint_tick + 1) % 6
        active = (self.speaking or amp > 0.02
                  or self.state in ("THINKING", "PROCESSING"))
        # During active speech / thinking, paint on every frame for buttery-smooth 60 FPS
        if active or _blinked or (self._paint_tick % 2 == 0):
            # Nothing is on screen when the window is hidden or minimised, so
            # rendering the avatar into it is pure waste — and this app is meant
            # to sit running all day. The animation state above keeps stepping,
            # so it picks up mid-motion instead of snapping when you come back.
            if self._on_screen():
                self.update()

    def _on_screen(self) -> bool:
        """True only when this canvas can actually be seen by the user."""
        try:
            if not self.isVisible():
                return False
            win = self.window()
            return not (win.isMinimized() or win.isHidden())
        except Exception:
            return True      # never let a visibility check stop the HUD drawing

    # ── reactor core ─────────────────────────────────────────────────────────
    # The centrepiece for anyone who did not want a face looking back at them.
    # Built from the same budget as the head — software QPainter, no GPU — and
    # from the same principle: everything on it means something. The rings turn
    # at a rate the state sets, the spectrum ring is the real audio level, and
    # the core brightens with the voice. Nothing here is decoration that moves
    # for its own sake, which is what made the old glowing orb feel dead.

    def _core_colours(self):
        if self.muted:
            return qcol(C.MUTED_C), qcol(C.MUTED_C)
        if self.speaking:
            return qcol(C.PRI), qcol(C.ACC)
        if self.state in ("THINKING", "PROCESSING"):
            return qcol(C.PRI), qcol(C.ACC2)
        if self.state == "LISTENING":
            return qcol(C.PRI), qcol(C.GREEN)
        return qcol(C.PRI), qcol(C.PRI_DIM)

    def _paint_core(self, p: QPainter, cx: float, cy: float, r: float,
                    W: float = 0.0, H: float = 0.0):
        """Draw the reactor at (cx, cy) with outer radius r, using the whole
        canvas (W x H) for the marks that frame it."""
        main, acc = self._core_colours()
        bg = qcol(C.BG)
        amp = self._amp_disp
        t = self._core_phase
        live = (self.speaking or amp > 0.04) and not self.muted

        def blend(col: QColor, a: float) -> QColor:
            """Pre-mix onto the background instead of asking Qt to composite.
            The raster engine's opaque path is several times faster than its
            translucent one, and everything here is a line or an arc."""
            k = max(0.0, min(1.0, a))
            return QColor(int(bg.red()   + (col.red()   - bg.red())   * k),
                          int(bg.green() + (col.green() - bg.green()) * k),
                          int(bg.blue()  + (col.blue()  - bg.blue())  * k))

        p.setBrush(Qt.BrushStyle.NoBrush)

        # 1. The atmosphere. One radial gradient doing what a stack of discs did
        #    badly: a wide, soft body of light that gives the thing presence
        #    before any detail is read. This single element decides whether the
        #    HUD looks vast or looks small, so it is drawn first and drawn big.
        # Concentrated rather than spread: a gradient reaching the outer rim
        # washes the whole disc a flat dim blue and reads as fog. Ending it at
        # two thirds leaves it a body of light with somewhere to fall off to,
        # which is what makes it look lit rather than tinted.
        lift = 1.0 + 0.55 * amp + (0.18 if self.speaking else 0.0)
        p.setPen(Qt.PenStyle.NoPen)
        for gr, a0, a1 in ((r * 0.70, 0.30, 0.0), (r * 0.34, 0.34, 0.0)):
            g = QRadialGradient(cx, cy, gr)
            g.setColorAt(0.00, blend(main, min(0.95, a0 * lift)))
            g.setColorAt(0.45, blend(main, min(0.95, a0 * lift * 0.52)))
            g.setColorAt(0.78, blend(main, min(0.95, a0 * lift * 0.18)))
            g.setColorAt(1.00, blend(main, a1))
            p.setBrush(QBrush(g))
            p.drawEllipse(QRectF(cx - gr, cy - gr, gr * 2, gr * 2))
        p.setBrush(Qt.BrushStyle.NoBrush)

        # 2. Frame marks at the corners of the whole canvas, not of the circle.
        #    They are what set the scale: the eye reads the reactor as filling
        #    the room rather than sitting in the middle of it.
        if W > 40 and H > 40:
            m, arm = min(W, H) * 0.035, min(W, H) * 0.055
            p.setPen(QPen(blend(main, 0.45), 1.4))
            for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                x = cx + sx * (W / 2 - m)
                y = cy + sy * (H / 2 - m)
                p.drawLine(QLineF(x, y, x - sx * arm, y))
                p.drawLine(QLineF(x, y, x, y - sy * arm))

        # 3. Crosshair across the full canvas, broken around the core so it
        #    frames the reactor rather than crossing it.
        p.setPen(QPen(blend(main, 0.16), 1))
        gap = r * 0.62
        if W > 40:
            p.drawLine(QLineF(cx - W / 2, cy, cx - gap, cy))
            p.drawLine(QLineF(cx + gap, cy, cx + W / 2, cy))
        if H > 40:
            p.drawLine(QLineF(cx, cy - H / 2, cx, cy - gap))
            p.drawLine(QLineF(cx, cy + gap, cx, cy + H / 2))

        # 4. Two thin outer circles. Sparse on purpose — a dense ring reads as a
        #    grey band at this size, and restraint is what made the original
        #    look expensive.
        for rr, a in ((1.00, 0.34), (0.93, 0.16)):
            rad = r * rr
            p.setPen(QPen(blend(main, a), 1))
            p.drawEllipse(QRectF(cx - rad, cy - rad, rad * 2, rad * 2))

        # 5. Long, sparse graduations: 24 majors reaching well in from the rim,
        #    with shorter minors between them.
        major, minor = [], []
        for i in range(72):
            a = math.radians(i * 5.0)
            ca, sa = math.cos(a), math.sin(a)
            if i % 3 == 0:
                major.append(QLineF(cx + ca * r * 0.885, cy + sa * r * 0.885,
                                    cx + ca * r * 0.985, cy + sa * r * 0.985))
            else:
                minor.append(QLineF(cx + ca * r * 0.945, cy + sa * r * 0.945,
                                    cx + ca * r * 0.985, cy + sa * r * 0.985))
        p.setPen(QPen(blend(main, 0.42), 1.3))
        p.drawLines(major)
        p.setPen(QPen(blend(main, 0.18), 1))
        p.drawLines(minor)

        # 6. Sweeping arcs. Long spans, not dashes — the original's grandeur
        #    came from a few big strokes. Speed is the state: idle drifts,
        #    thinking hurries, speaking runs.
        rate = 1.0 + (1.9 if self.state in ("THINKING", "PROCESSING") else 0.0) \
                   + (1.2 if self.speaking else 0.0)
        for k, (rr, span, count, dirn, col, a, wid) in enumerate((
                (0.955, 118, 2, +1, acc,  0.75, 2.0),
                (0.845, 82,  3, -1, main, 0.38, 1.3),
                (0.760, 150, 1, +1, acc,  0.45, 1.6),
                (0.660, 64,  4, -1, main, 0.26, 1.1),
                (0.545, 128, 2, +1, main, 0.30, 1.2))):
            rad = r * rr
            p.setPen(QPen(blend(col, a), wid))
            box = QRectF(cx - rad, cy - rad, rad * 2, rad * 2)
            base = (t * rate * (9 + k * 6) * dirn) % 360.0
            for sgm in range(count):
                p.drawArc(box, int((base + sgm * (360.0 / count)) * 16),
                          int(span * 16))

        # 7. The voice, as a ring of graduations that grow with it. Kept out at
        #    a wide radius so it never crowds the middle.
        n = 60
        ring = r * 0.415
        spikes = []
        for i in range(n):
            a = math.radians(i * (360.0 / n))
            ca, sa = math.cos(a), math.sin(a)
            wob = 0.5 + 0.5 * math.sin(t * 2.3 + i * 0.42)
            idle = 0.018 + 0.012 * math.sin(t * 1.2 + i * 0.7)
            h = r * (idle + (amp * 0.20 * wob if live else 0.0))
            spikes.append(QLineF(cx + ca * ring, cy + sa * ring,
                                 cx + ca * (ring + h), cy + sa * (ring + h)))
        p.setPen(QPen(blend(acc if live else main, 0.25 + 0.5 * amp), 1.6))
        p.drawLines(spikes)

        # 8. The inner ring the name sits in.
        inner = r * 0.355
        p.setPen(QPen(blend(acc, 0.30 + 0.45 * amp), 1.5))
        p.drawEllipse(QRectF(cx - inner, cy - inner, inner * 2, inner * 2))

        # 9. The name, sized from the string rather than from the radius alone:
        #    "S.H.A.V.I.S." and a name someone renamed to "MAX" are very
        #    different widths, and a fixed fraction of r spills one of them past
        #    the ring it is supposed to sit inside.
        name = self._assistant_name or ""
        if name:
            space = max(1.0, r * 0.018)
            fsz = max(8, int(min(r * 0.105,
                                 (inner * 1.75) / max(1, len(name)) * 1.6 - space)))
            f = QFont("Courier New", fsz, QFont.Weight.Bold)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, space)
            p.setFont(f)
            p.setPen(QPen(blend(qcol(C.WHITE), 0.6 + 0.4 * min(1.0, amp * 2)), 1))
            p.drawText(QRectF(cx - r, cy - fsz, r * 2, fsz * 2),
                       Qt.AlignmentFlag.AlignCenter, name)

    def set_readouts(self, cpu: float, mem: float, net: str) -> None:
        self._ro = (max(0.0, min(100.0, float(cpu))), max(0.0, min(100.0, float(mem))), str(net or ""))

    def set_connectors(self, lines) -> None:
        self._lines = [list(l) for l in (lines or [])]

    def start_boot(self) -> None:
        if LOOK.get("boot", True) and LOOK.motion > 0:
            self._boot_t0 = time.time()

    def _boot(self, start: float, dur: float = 0.34) -> float:
        if self._boot_t0 is None:
            return 1.0
        b = (time.time() - self._boot_t0) / 1.0
        if b >= 1.15:
            self._boot_t0 = None
            return 1.0
        x = max(0.0, min(1.0, (b - start) / dur))
        return x * x * (3 - 2 * x)

    def _band(self):
        W, H = self.width(), self.height()
        cx, cy = W / 2, H / 2
        fw = min(W, H)
        sy = min(cy + fw * 0.40, H - 72.0)
        band_t = 14.0
        band_h = max(60.0, sy - 12.0 - band_t)
        return W, H, cx, sy, band_t, band_h

    def core_geometry(self):
        W, H, cx, sy, band_t, band_h = self._band()
        if self.hud_style == "deck":
            k = 2.28 if LOOK.hud else 2.12
            r = min(W * (0.33 if LOOK.hud else 0.36), band_h / k)
            return cx, band_t + band_h / 2.0, r
        fw = min(W, H)
        if self.hud_style == "face":
            r_head = min(fw * 0.355, band_h / 2.2)
            if self._avatar is not None:
                r_head = min(fw * 0.355, band_h / (self._avatar.SPAN + 0.08))
                head_cy = band_t + (band_h - self._avatar.SPAN * r_head) / 2.0 + r_head
                return cx, head_cy, r_head * 1.05
            return cx, band_t + band_h / 2.0, r_head
        if self._reactor is not None:
            ext = Reactor3D.TOP + Reactor3D.BOTTOM
            r = min(W * 0.25, band_h / ext)
            core_cy = band_t + (band_h - ext * r) / 2.0 + Reactor3D.TOP * r
            return cx, core_cy, r * 1.2
        r = min(W * 0.46, band_h / 2.0)
        return cx, band_t + band_h / 2.0, r

    def _ground(self, p: QPainter, W: int, H: int) -> bool:
        try:
            root = self.window().centralWidget()
            if not isinstance(root, HudRoot):
                return False
            pm = root.picture()
            off = self.mapTo(root, QPoint(0, 0))
            d = pm.devicePixelRatio()
            p.drawPixmap(QRectF(0, 0, W, H), pm, QRectF(off.x() * d, off.y() * d, W * d, H * d))
            return True
        except Exception:
            return False

    def _paint_atmosphere(self, p: QPainter, W: int, H: int) -> None:
        t = self._mphase
        p.setPen(Qt.PenStyle.NoPen)
        for (x0, y0, sp, sz, ph, white) in self._motes:
            y = ((y0 - t * sp * 0.018) % 1.0) * H
            x = x0 * W + math.sin(t * 0.3 + ph) * 8
            a = 0.10 + 0.22 * (0.5 + 0.5 * math.sin(t * 1.3 + ph))
            p.setBrush(QBrush(with_alpha(C.WHITE if white else C.PRI, a)))
            p.drawEllipse(QPointF(x, y), sz, sz)
        for i, line in enumerate(self._lines):
            if len(line) < 2 or LOOK.motion <= 0:
                continue
            segs = [(line[k], line[k + 1]) for k in range(len(line) - 1)]
            lens = [math.hypot(b.x() - a.x(), b.y() - a.y()) for a, b in segs]
            total = sum(lens) or 1.0
            f = ((t * 0.32 + i * 0.37) % 1.0)
            d = f * total
            for (a, b), ln in zip(segs, lens):
                if d <= ln:
                    k = d / max(1e-6, ln)
                    x, y = a.x() + (b.x() - a.x()) * k, a.y() + (b.y() - a.y()) * k
                    fade = math.sin(f * math.pi)
                    g = QRadialGradient(x, y, 8)
                    g.setColorAt(0.0, with_alpha(C.WHITE, 0.9 * fade))
                    g.setColorAt(0.35, with_alpha(C.PRI, 0.5 * fade))
                    g.setColorAt(1.0, with_alpha(C.PRI, 0.0))
                    p.setBrush(QBrush(g))
                    p.drawEllipse(QPointF(x, y), 8, 8)
                    break
                d -= ln

    def _paint_reactor_3d(self, p: QPainter, cx: float, cy: float, r: float, W: float, H: float) -> None:
        if self._reactor is None:
            self._paint_core(p, cx, cy, r, W, H)
            return
        main, acc = self._core_colours()
        amp = self._amp_disp
        live = (self.speaking or amp > 0.04) and not self.muted
        self._reactor.paint(p, cx, cy, r, main, acc, qcol(C.WHITE), amp, live,
                            self._assistant_name or "SHAVIS")

    def _paint_deck(self, p: QPainter, cx0: float, cy0: float, r: float) -> None:
        t = self._mphase * 2.08
        amp = self._amp_disp
        gk = LOOK.glow
        if self.muted:
            main = acc = qcol(C.MUTED_C)
        elif self.speaking:
            main, acc = qcol(C.PRI), qcol(C.AMB)
        elif self.state in ("THINKING", "PROCESSING"):
            main, acc = qcol(C.PRI), qcol(C.ACC2)
        elif self.state == "LISTENING":
            main, acc = qcol(C.PRI), qcol(C.GREEN)
        else:
            main, acc = qcol(C.PRI), qcol(C.PRI)
        cpu, mem, net = getattr(self, "_ro", (0.0, 0.0, ""))
        par_x, par_y = self._par

        def at(depth):
            return cx0 + par_x * depth * 12.0, cy0 + par_y * depth * 9.0

        def arc(c, rad, width, start_deg, span_deg, col, alpha, cap=Qt.PenCapStyle.FlatCap):
            pen = QPen(with_alpha(col, max(0.0, min(1.0, alpha))), width)
            pen.setCapStyle(cap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(c[0] - rad, c[1] - rad, rad * 2, rad * 2),
                      int(start_deg * 16), int(span_deg * 16))

        def arc_text(c, text, rad, centre_deg, size, col, bottom=False):
            p.setFont(px_font(size, QFont.Weight.DemiBold, spacing=0))
            fm = p.fontMetrics()
            step = math.degrees((fm.horizontalAdvance("M") * 1.05) / max(1.0, rad))
            n = len(text)
            p.setPen(QPen(col))
            for i, ch in enumerate(text):
                off = (i - (n - 1) / 2) * step
                ang = centre_deg - off if bottom else centre_deg + off
                ar = math.radians(ang)
                p.save()
                p.translate(c[0] + math.cos(ar) * rad, c[1] + math.sin(ar) * rad)
                p.rotate(ang - 90 if bottom else ang + 90)
                p.drawText(QRectF(-8, -8, 16, 16), Qt.AlignmentFlag.AlignCenter, ch)
                p.restore()

        b = self._boot(0.0, 0.3)
        c = at(1.0)
        glow = QRadialGradient(c[0], c[1], r * 1.1)
        glow.setColorAt(0.0, with_alpha(acc if self.speaking else main, min(0.4, 0.16 * gk) * b))
        glow.setColorAt(0.6, with_alpha(main, 0.04 * gk * b))
        glow.setColorAt(1.0, with_alpha(main, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(c[0], c[1]), r * 1.1, r * 1.1)

        b = self._boot(0.62, 0.5)
        if b > 0:
            c = at(0.0)
            p.setPen(QPen(with_alpha(main, 0.35), 1))
            for i in range(int(180 * b)):
                deg = i * 2
                a = math.radians(deg - 90)
                long_ = deg % 10 == 0
                r0 = r * (0.965 if long_ else 0.98)
                p.drawLine(QLineF(c[0] + math.cos(a) * r0, c[1] + math.sin(a) * r0,
                                  c[0] + math.cos(a) * r, c[1] + math.sin(a) * r))
            if r > 150 and b >= 1.0:
                p.setFont(px_font(8, mono=True))
                p.setPen(QPen(with_alpha(main, 0.55)))
                for deg in range(0, 360, 30):
                    a = math.radians(deg - 90)
                    tx, ty = c[0] + math.cos(a) * r * 1.055, c[1] + math.sin(a) * r * 1.055
                    p.drawText(QRectF(tx - 16, ty - 7, 32, 14), Qt.AlignmentFlag.AlignCenter, f"{deg:03d}")
            arc_r = r * 1.0 + 6
            for k in range(4):
                st = 45 + k * 90 + t * 2.5
                arc(c, arc_r, 2.2, st - 9, 18, main, 0.85 * b)

        b = self._boot(0.52)
        if b > 0:
            c = at(0.2)
            seg_r = r * 0.90 * (0.75 + 0.25 * b)
            head = (t * 22.0) % 360.0
            for i in range(36):
                st = i * 10 - t * 6
                d = ((head - (st % 360.0)) % 360.0)
                hot = max(0.0, 1.0 - d / 90.0)
                arc(c, seg_r, max(2.0, r * 0.012), st, 7.0, main,
                    (0.35 + (0.25 if i % 3 == 0 else 0) + 0.55 * hot) * b)

        b = self._boot(0.44)
        if b > 0:
            c = at(0.35)
            rr, wd = r * 0.80, max(5.0, r * 0.045)
            for side, value, label in ((-1, cpu, "CPU"), (1, mem, "MEM")):
                centre = 180.0 if side < 0 else 0.0
                start = centre - 55.0 if side < 0 else centre + 55.0
                span = 110.0 if side < 0 else -110.0
                arc(c, rr, wd, start, span, main, 0.10 * b)
                hot = qcol(C.AMB) if value >= 85 else main
                arc(c, rr, wd, start, span * value / 100.0 * b, hot, 0.9 * b)
                arc(c, rr, wd * 2.4, start, span * value / 100.0 * b, hot, 0.10 * b)
                if r > 120 and b >= 1.0:
                    inner_x = c[0] + side * (rr - wd - r * 0.035)
                    al = Qt.AlignmentFlag.AlignRight if side > 0 else Qt.AlignmentFlag.AlignLeft
                    bx = inner_x - 90 if side > 0 else inner_x
                    p.setFont(px_font(9, QFont.Weight.DemiBold, spacing=1.6))
                    p.setPen(QPen(with_alpha(main, 0.75)))
                    p.drawText(QRectF(bx, c[1] - 24, 90, 14), al | Qt.AlignmentFlag.AlignVCenter, label)
                    p.setFont(px_font(14, QFont.Weight.DemiBold, mono=True))
                    p.setPen(QPen(hot if value >= 85 else qcol(C.WHITE)))
                    p.drawText(QRectF(bx, c[1] - 9, 90, 20), al | Qt.AlignmentFlag.AlignVCenter, f"{value:.0f}%")
            if r > 140 and b >= 1.0:
                fs = max(8.0, min(11.0, r * 0.034))
                name = str(self._assistant_name or "SHAVIS").upper()[:18]
                arc_text(c, " ".join(name), rr, -90.0, fs, with_alpha(C.WHITE, 0.85))
                arc_text(c, "SHAVIS  SI", rr, 90.0, fs * 0.85, with_alpha(main, 0.65), bottom=True)
            if net and r > 120 and b >= 1.0:
                p.setFont(px_font(9, mono=True))
                p.setPen(QPen(with_alpha(main, 0.65)))
                p.drawText(QRectF(c[0] - 80, c[1] + r * 0.62, 160, 14), Qt.AlignmentFlag.AlignCenter, f"NET  {net}")

        b = self._boot(0.36)
        if b > 0:
            c = at(0.5)
            sweep_r = r * 0.70 * (0.7 + 0.3 * b)
            ang = (t * 40.0) % 360.0
            cg = QConicalGradient(c[0], c[1], -ang)
            cg.setColorAt(0.0, with_alpha(main, 0.22 * b))
            cg.setColorAt(0.12, with_alpha(main, 0.0))
            cg.setColorAt(1.0, with_alpha(main, 0.0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(cg))
            p.drawEllipse(QPointF(c[0], c[1]), sweep_r, sweep_r)
            arc(c, sweep_r, 1.0, 0.0, 360.0, main, 0.25 * b)

        b = self._boot(0.30)
        if b > 0:
            c = at(0.75)
            for k, (tilt, rx, ry, sp) in enumerate(((24.0, 0.68, 0.20, 0.9), (-38.0, 0.62, 0.17, -1.3))):
                p.save()
                p.translate(c[0], c[1])
                p.rotate(tilt + t * (2.0 if k == 0 else -1.6))
                pen = QPen(with_alpha(main, 0.30 * b), 1)
                pen.setDashPattern([3, 4])
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(0, 0), r * rx * b, r * ry * b)
                a = t * sp
                dx, dy = math.cos(a) * r * rx * b, math.sin(a) * r * ry * b
                dg = QRadialGradient(dx, dy, 7)
                dg.setColorAt(0.0, with_alpha(C.WHITE, 0.95 * b))
                dg.setColorAt(0.4, with_alpha(acc, 0.6 * b))
                dg.setColorAt(1.0, with_alpha(acc, 0.0))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(dg))
                p.drawEllipse(QPointF(dx, dy), 7, 7)
                p.restore()

        b = self._boot(0.22)
        if b > 0:
            c = at(0.6)
            for k, (rad, sp, n, alpha) in enumerate(((0.60, 18, 3, 0.7), (0.52, -26, 5, 0.5), (0.45, 34, 2, 0.8))):
                gap = 360.0 / n
                for j in range(n):
                    arc(c, r * rad * (0.7 + 0.3 * b), 1.6 if k != 2 else 3.0, j * gap + t * sp,
                        gap * 0.62 * b, acc if k == 2 else main, alpha * b)

        b = self._boot(0.14)
        if b > 0:
            c = at(0.9)
            hr = r * 0.36 * b
            rot = t * 0.25 + amp * 0.4
            hexa = QPolygonF([QPointF(c[0] + math.cos(rot + i * math.pi / 3) * hr,
                                      c[1] + math.sin(rot + i * math.pi / 3) * hr) for i in range(6)])
            p.setPen(QPen(with_alpha(main, 0.55 * b), 1.3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolygon(hexa)
            p.setPen(QPen(with_alpha(main, 0.25 * b), 1))
            for i in range(6):
                a = rot + i * math.pi / 3
                p.drawLine(QLineF(c[0] + math.cos(a) * hr, c[1] + math.sin(a) * hr,
                                  c[0] + math.cos(a) * hr * 1.18, c[1] + math.sin(a) * hr * 1.18))

        b = self._boot(0.06)
        if b > 0:
            c = at(1.0)
            inner = r * 0.17
            lw = max(2.0, r * 0.011)
            for i in range(60):
                if i / 60 > b:
                    break
                a = i / 60 * math.tau - math.pi / 2
                idle = 0.10 + 0.06 * math.sin(t * 2.0 + i * 0.9)
                live = amp * (0.55 + 0.45 * abs(math.sin(t * 6.0 + i * 0.7)))
                h = r * 0.15 * max(idle, min(1.0, live * 1.7))
                pen = QPen(with_alpha(acc, 0.95 if amp > 0.04 else 0.55), lw)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.drawLine(QLineF(c[0] + math.cos(a) * inner, c[1] + math.sin(a) * inner,
                                  c[0] + math.cos(a) * (inner + h), c[1] + math.sin(a) * (inner + h)))

        b = self._boot(0.0, 0.25)
        c = at(1.1)
        breathe = 1.0 + 0.05 * math.sin(t * 2.2) + 0.25 * amp
        cr = r * 0.13 * breathe * (0.3 + 0.7 * b)
        core = QRadialGradient(c[0], c[1], cr)
        core.setColorAt(0.0, with_alpha(C.WHITE, 0.97))
        core.setColorAt(0.35, with_alpha(acc, min(1.0, 0.75 * max(0.6, gk))))
        core.setColorAt(1.0, with_alpha(acc, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(core))
        p.drawEllipse(QPointF(c[0], c[1]), cr, cr)
        arc(c, r * 0.135 * (0.3 + 0.7 * b), 1.4, 0.0, 360.0, acc, 0.8 * b)

    def _paint_avatar_frame(self, p: QPainter, cx: float, band_t: float, band_h: float,
                            w: float, main: QColor, acc: QColor) -> None:
        """Animated holographic telemetry frame and reactive glow behind the 3D avatar."""
        cy_box = band_t + band_h * 0.48
        r = min(w * 0.48, band_h * 0.48)
        amp = self._amp_disp
        t = self._core_phase

        p.setPen(Qt.PenStyle.NoPen)
        g = QRadialGradient(cx, cy_box, r * 1.05)
        alpha0 = int(42 + 78 * min(1.0, amp * 1.6)) if not self.muted else 20
        glow_col = acc if (self.speaking or amp > 0.05) else main
        g.setColorAt(0.0, QColor(glow_col.red(), glow_col.green(), glow_col.blue(), alpha0))
        g.setColorAt(0.55, QColor(glow_col.red(), glow_col.green(), glow_col.blue(), int(alpha0 * 0.35)))
        g.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setBrush(QBrush(g))
        p.drawEllipse(QRectF(cx - r, cy_box - r, r * 2, r * 2))

        p.setBrush(Qt.BrushStyle.NoBrush)
        for rr, speed, span, wid, col, a in (
            (0.96, 12.0, 72, 1.5, main, 95),
            (0.88, -18.0, 56, 1.4, acc, 125),
        ):
            rad = r * rr
            c = QColor(col)
            c.setAlpha(a)
            p.setPen(QPen(c, wid))
            box = QRectF(cx - rad, cy_box - rad, rad * 2, rad * 2)
            base = (t * speed) % 360.0
            for k in range(2):
                p.drawArc(box, int((base + k * 180) * 16), int(span * 16))

        pad = 12
        x0 = max(12.0, cx - w / 2.0 - pad)
        x1 = min(self.width() - 12.0, cx + w / 2.0 + pad)
        y0 = max(8.0, band_t)
        y1 = band_t + band_h
        arm = 18.0
        c_brk = QColor(main)
        c_brk.setAlpha(155)
        p.setPen(QPen(c_brk, 1.6))
        for sx, bx in ((1, x0), (-1, x1)):
            for sy, by in ((1, y0), (-1, y1)):
                p.drawLine(QLineF(bx, by, bx + sx * arm, by))
                p.drawLine(QLineF(bx, by, bx, by + sy * arm))

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H, cx, _sy, _band_t, _band_h = self._band()
        fw = min(W, H)

        hud = LOOK.hud and self._ground(p, W, H)
        if not hud:
            p.fillRect(self.rect(), qcol(C.BG))
            _gkey = (W, H, C.PRI_GHO)
            if self._grid_cache is None or self._grid_key != _gkey:
                self._grid_cache = self._make_grid(W, H)
                self._grid_key = _gkey
            p.drawPixmap(0, 0, self._grid_cache)
        else:
            self._paint_atmosphere(p, W, H)

        _sy_status = min(H / 2 + fw * 0.40, H - 72.0)
        _band_t = 12.0
        _band_h = max(60.0, _sy_status - 12.0 - _band_t)

        win = self.window()
        overlays = ('_overlay', '_customize_overlay', '_remote_overlay', '_audio_overlay', '_memory_overlay',
                    '_confirm_overlay', '_plugin_manager_overlay', '_plugin_settings_overlay', '_extra_settings',
                    '_command_palette_overlay', '_skills_hub_overlay', '_quick_drawer', '_appearance_overlay',
                    '_providers_overlay', '_about_overlay', '_ota_overlay', '_lock_screen')
        any_open = any((ov := getattr(win, n, None)) is not None and not ov.isHidden() for n in overlays)

        if self.hud_style == "deck":
            if hasattr(self, "avatar_view") and self.avatar_view and not self.avatar_view.isHidden():
                self.avatar_view.hide()
            gx, gy, r = self.core_geometry()
            self._paint_deck(p, gx, gy, r)
        elif self.hud_style == "face" and (self._avatar is not None or (hasattr(self, "avatar_view") and self.avatar_view)):
            _span = self._avatar.SPAN if self._avatar is not None else 2.2
            _r_head = min(fw * 0.355, _band_h / (_span + 0.08))
            _head_cy = _band_t + (_band_h - _span * _r_head) / 2.0 + _r_head
            if self.muted:
                _main = _acc = qcol(C.MUTED_C)
            else:
                _main = qcol(C.PRI)
                if self.speaking:
                    _acc = qcol(C.ACC)
                elif self.state in ("THINKING", "PROCESSING"):
                    _acc = qcol(C.ACC2)
                elif self.state == "LISTENING":
                    _acc = qcol(C.GREEN)
                else:
                    _acc = qcol(C.PRI)
            if hasattr(self, 'avatar_view') and self.avatar_view:
                _w = min(_r_head * 3.5, W - 60)
                self._paint_avatar_frame(p, cx, _band_t, _band_h, _w, _main, _acc)
                self.avatar_view.setGeometry(max(30, int(cx - _w / 2)), int(_band_t), int(_w), int(_band_h))
                if any_open:
                    if not self.avatar_view.isHidden():
                        self.avatar_view.hide()
                else:
                    if self.avatar_view.isHidden():
                        self.avatar_view.show()
            elif self._avatar is not None:
                self._avatar.paint(p, cx, _head_cy, _r_head, _main, _acc, qcol(C.BG))
        else:
            if hasattr(self, "avatar_view") and self.avatar_view and not self.avatar_view.isHidden():
                self.avatar_view.hide()
            if self._reactor is not None:
                ext = Reactor3D.TOP + Reactor3D.BOTTOM
                _r = min(W * 0.25, _band_h / ext)
                _cy_r = _band_t + (_band_h - ext * _r) / 2.0 + Reactor3D.TOP * _r
                self._paint_reactor_3d(p, cx, _cy_r, _r, W, _band_h)
            else:
                _r = min(W * 0.46, _band_h / 2.0)
                self._paint_core(p, cx, _band_t + _band_h / 2.0, _r, W, _band_h)

        # Status capsule pill
        sy = _sy_status
        if self.muted:
            txt, col = "⊘  MUTED", qcol(C.MUTED_C)
        elif self.speaking:
            txt, col = "●  SPEAKING", qcol(C.ACC)
        elif self.state == "THINKING":
            sym = "◈" if self._blink else "◇"
            txt, col = f"{sym}  THINKING", qcol(C.ACC2)
        elif self.state == "PROCESSING":
            sym = "▷" if self._blink else "▶"
            txt, col = f"{sym}  PROCESSING", qcol(C.ACC2)
        elif self.state == "LISTENING":
            sym = "●" if self._blink else "○"
            txt, col = f"{sym}  LISTENING", qcol(C.GREEN)
        else:
            sym = "●" if self._blink else "○"
            txt, col = f"{sym}  {self.state}", qcol(C.PRI)

        pill_w, pill_h = 186.0, 26.0
        pill_rect = QRectF(cx - pill_w / 2.0, sy, pill_w, pill_h)
        p.setBrush(QBrush(qcol(C.PANEL2, 220)))
        rim_pill = QColor(col)
        rim_pill.setAlpha(155)
        p.setPen(QPen(rim_pill, 1.2))
        p.drawRoundedRect(pill_rect, pill_h / 2.0, pill_h / 2.0)
        p.setPen(QPen(col, 1))
        p.setFont(px_font(10, QFont.Weight.DemiBold, spacing=1.6))
        p.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, txt)

        # Live waveform
        amp = self._amp_disp
        if hud:
            wy = sy + 44
            span = min(W * 0.62, 460.0)
            N = 110
            t = self._mphase * 2.08
            path = QPainterPath()
            for i in range(N + 1):
                u = i / N
                env = math.sin(u * math.pi) ** 1.5
                x = cx - span / 2 + u * span
                if self.muted:
                    yv = 0.0
                else:
                    wave = (math.sin(u * 23 + t * 7.0) * 0.55 + math.sin(u * 41 - t * 11.0) * 0.30
                            + math.sin(u * 9 + t * 3.0) * 0.15)
                    yv = env * (1.8 + amp * 22.0) * wave
                (path.moveTo if i == 0 else path.lineTo)(QPointF(x, wy - yv))
            base = col if (amp > 0.05 or self.muted) else qcol(C.PRI)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(with_alpha(base, 0.14), 5))
            p.drawPath(path)
            p.setPen(QPen(with_alpha(base, 0.92), 1.5))
            p.drawPath(path)
            p.setPen(QPen(with_alpha(base, 0.25), 1))
            p.drawLine(QLineF(cx - span / 2 - 18, wy, cx - span / 2 - 4, wy))
            p.drawLine(QLineF(cx + span / 2 + 4, wy, cx + span / 2 + 18, wy))
        else:
            wy = sy + 32
            N, bw = 40, 7
            wx0 = (W - N * bw) / 2
            mid = (N - 1) / 2.0
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(N):
                if self.muted:
                    hgt, cl = 2, qcol(C.MUTED_C)
                else:
                    env = (1.0 - abs(i - mid) / mid) ** 0.72
                    shimmer = 0.55 + 0.45 * math.sin(self._tick * 0.18 + i * 0.65)
                    idle = 3.0 + 2.2 * math.sin(self._tick * 0.09 + i * 0.55)
                    hgt = int(max(3, min(22, idle + amp * 20.0 * env * shimmer)))
                    cl = qcol(C.PRI) if (amp > 0.05 and hgt > 11) else (qcol(C.PRI_DIM) if amp > 0.05 else qcol(C.BORDER_B))
                p.setBrush(QBrush(cl))
                p.drawRoundedRect(QRectF(wx0 + i * bw, wy + 20 - hgt, bw - 2, hgt), 1.5, 1.5)

        p.end()

class MetricBar(QWidget):

    def __init__(self, label: str, color: str = C.PRI, parent=None):
        super().__init__(parent)
        self._label = label
        self._color = color
        self._value = 0.0       # 0–100
        self._text  = "--"
        self.setFixedHeight(30)
        self.setMinimumWidth(80)

    def set_value(self, pct: float, text: str):
        v = max(0.0, min(100.0, pct))
        if v == self._value and text == self._text:
            return          # unchanged — skip the repaint
        self._value = v
        self._text  = text
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()

        p.setBrush(QBrush(qcol(C.PANEL2)))
        p.setPen(QPen(qcol(C.BORDER), 1))
        p.drawRoundedRect(QRectF(1, 1, W - 2, H - 2), 7, 7)

        bar_h   = 4
        bar_y   = H - bar_h - 5
        bar_w   = W - 16
        bar_x   = 8
        fill_w  = int(bar_w * self._value / 100)

        p.setBrush(QBrush(qcol(C.BAR_BG)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, bar_h), 2, 2)

        if self._value > 85:
            bar_col = qcol(C.RED)
        elif self._value > 65:
            bar_col = qcol(C.ACC)
        else:
            bar_col = qcol(self._color)

        if fill_w > 0:
            p.setBrush(QBrush(bar_col))
            p.drawRoundedRect(QRectF(bar_x, bar_y, fill_w, bar_h), 2, 2)

        p.setFont(QFont("Segoe UI" if _OS == "Windows" else "Courier New", 8, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.TEXT_DIM), 1))
        p.drawText(QRectF(8, 3, 56, 15), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._label)

        p.setFont(QFont("Consolas" if _OS == "Windows" else "Courier New", 9, QFont.Weight.Bold))
        p.setPen(QPen(bar_col if self._text != "--" else qcol(C.TEXT_DIM), 1))
        p.drawText(QRectF(0, 3, W - 8, 15), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._text)

        p.end()

class LogWidget(QTextEdit):
    _sig = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        # Cap scrollback so an hours-long session can't grow the document
        # without bound — keeps memory flat and every insert cheap. Oldest
        # lines drop off the top automatically.
        self.document().setMaximumBlockCount(600)
        self.setFont(QFont("Segoe UI" if _OS == "Windows" else "Courier New", 9))
        self.setPlaceholderText(
            "SHAVIS SI Ready — speak naturally or type a command.\n\n"
            "• Top Mode Dock — Open Smart Learning, Whiteboard, Focus, Notes, Jobs & Leads\n"
            "• 🔥 Skill Store — Top famous GitHub & viral tools (or say 'Install Playwright')\n"
            "• Ctrl+K — Command Palette   ·   👂 WAKE NOW — Instant Wake / Sleep"
        )
        self.setStyleSheet(f"""
            QTextEdit {{
                background: {C.PANEL};
                color: {C.TEXT};
                border: 1px solid {C.BORDER};
                border-radius: 10px;
                padding: 10px;
                selection-background-color: {C.PRI_GHO};
            }}
            QScrollBar:vertical {{
                background: transparent;
                width: 6px;
                border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {C.BORDER_B};
                border-radius: 3px;
                min-height: 20px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {C.PRI};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
        """)
        self._queue: list[str] = []
        self._typing  = False
        self._text    = ""
        self._pos     = 0
        self._tag     = "sys"
        self._ai_name_lc = "shavis"   # updated when assistant name changes
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._sig.connect(self._enqueue)

    def append_log(self, text: str):
        self._sig.emit(text)

    def _enqueue(self, text: str):
        self._queue.append(text)
        if not self._typing:
            self._next()

    def _next(self):
        if not self._queue:
            self._typing = False
            return
        self._typing = True
        self._text   = self._queue.pop(0)
        self._pos    = 0
        tl = self._text.lower()
        _ai_pfx = f"{self._ai_name_lc}:"
        if   tl.startswith("you:"):                              self._tag = "you"
        elif tl.startswith(_ai_pfx) or tl.startswith("shavis:"): self._tag = "ai"
        elif tl.startswith("file:"):                             self._tag = "file"
        elif "err" in tl:                                        self._tag = "err"
        else:                                                    self._tag = "sys"
        if self._tag in ("sys", "err", "file"):
            self._insert_whole_line()
        else:
            self._tmr.start(7)

    def _tag_color(self) -> QColor:
        return {
            "you":  qcol(C.WHITE),
            "ai":   qcol(C.PRI),
            "err":  qcol(C.RED),
            "file": qcol(C.GREEN),
            "sys":  qcol(C.TEXT_MED),
        }.get(self._tag, qcol(C.TEXT))

    def _insert_whole_line(self):
        cur = self.textCursor()
        fmt = cur.charFormat()
        fmt.setForeground(QBrush(self._tag_color()))
        fmt.setFontWeight(QFont.Weight.Bold if self._tag == "err" else QFont.Weight.Normal)
        cur.movePosition(cur.MoveOperation.End)
        cur.insertText(self._text + "\n", fmt)
        self.setTextCursor(cur)
        self.ensureCursorVisible()
        QTimer.singleShot(8, self._next)

    def _step(self):
        if self._pos < len(self._text):
            chunk = self._text[self._pos:self._pos + 5]
            cur = self.textCursor()
            fmt = cur.charFormat()
            fmt.setForeground(QBrush(self._tag_color()))
            fmt.setFontWeight(QFont.Weight.Bold if self._pos == 0 and ":" in chunk else QFont.Weight.Normal)
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText(chunk, fmt)
            self.setTextCursor(cur)
            self.ensureCursorVisible()
            self._pos += len(chunk)
        else:
            self._tmr.stop()
            cur = self.textCursor()
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText("\n")
            self.setTextCursor(cur)
            self.ensureCursorVisible()
            QTimer.singleShot(12, self._next)

_FILE_ICONS = {
    "image":   ("🖼", "#00d4ff"), "video":   ("🎬", "#ff6b00"),
    "audio":   ("🎵", "#cc44ff"), "pdf":     ("📄", "#ff4444"),
    "word":    ("📝", "#4488ff"), "excel":   ("📊", "#44bb44"),
    "code":    ("💻", "#ffcc00"), "archive": ("📦", "#ff8844"),
    "pptx":    ("📊", "#ff6622"), "text":    ("📃", "#aaaaaa"),
    "data":    ("🔧", "#88ddff"), "unknown": ("📎", "#888888"),
}
_EXT_TO_CAT = {
    **dict.fromkeys(["jpg","jpeg","png","gif","webp","bmp","tiff","svg","ico"], "image"),
    **dict.fromkeys(["mp4","avi","mov","mkv","wmv","flv","webm","m4v"],         "video"),
    **dict.fromkeys(["mp3","wav","ogg","m4a","aac","flac","wma","opus"],        "audio"),
    **dict.fromkeys(["pdf"],                                                     "pdf"),
    **dict.fromkeys(["doc","docx"],                                              "word"),
    **dict.fromkeys(["xls","xlsx","ods"],                                        "excel"),
    **dict.fromkeys(["ppt","pptx"],                                              "pptx"),
    **dict.fromkeys(["py","js","ts","jsx","tsx","html","css","java","c","cpp",
                     "cs","go","rs","rb","php","swift","kt","sh","sql","lua"],   "code"),
    **dict.fromkeys(["zip","rar","tar","gz","7z","bz2","xz"],                   "archive"),
    **dict.fromkeys(["txt","md","rst","log"],                                    "text"),
    **dict.fromkeys(["csv","tsv","json","xml"],                                  "data"),
}

def _file_category(path: Path) -> str:
    return _EXT_TO_CAT.get(path.suffix.lower().lstrip("."), "unknown")

def _fmt_size(size: int) -> str:
    if   size < 1024:    return f"{size} B"
    elif size < 1024**2: return f"{size/1024:.1f} KB"
    elif size < 1024**3: return f"{size/1024**2:.1f} MB"
    else:                return f"{size/1024**3:.1f} GB"


class FileDropZone(QWidget):
    file_selected = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(100)
        self._current_file: str | None = None
        self._hovering  = False
        self._drag_over = False
        self._dash_offset = 0.0
        self._anim_tmr = QTimer(self)
        self._anim_tmr.timeout.connect(self._animate)
        self._anim_tmr.start(40)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._canvas = _DropCanvas(self)
        layout.addWidget(self._canvas)

    def _animate(self):
        # The marching-ants dashed border is only meaningful while the user is
        # hovering or dragging a file over the zone. When idle, skip the repaint
        # entirely instead of redrawing the whole zone 25×/s forever — that idle
        # repaint held the GIL and stole time from the audio/response threads.
        if not (self._hovering or self._drag_over):
            return
        self._dash_offset = (self._dash_offset + 0.8) % 20
        self._canvas.update()

    def dragEnterEvent(self, e: QDragEnterEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._drag_over = True; self._canvas.update()

    def dragLeaveEvent(self, e):
        self._drag_over = False; self._canvas.update()

    def dropEvent(self, e: QDropEvent):
        self._drag_over = False
        urls = e.mimeData().urls()
        if urls:
            path = urls[0].toLocalFile()
            if Path(path).is_file():
                self._set_file(path)
        self._canvas.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._browse()

    def enterEvent(self, e):
        self._hovering = True; self._canvas.update()

    def leaveEvent(self, e):
        self._hovering = False; self._canvas.update()

    def current_file(self) -> str | None:
        return self._current_file

    def clear_file(self):
        self._current_file = None; self._canvas.update()

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select a file for SHAVIS", str(Path.home()),
            "All Files (*.*);;"
            "Images (*.jpg *.jpeg *.png *.gif *.webp *.bmp *.svg);;"
            "Documents (*.pdf *.docx *.txt *.md *.pptx);;"
            "Data (*.csv *.xlsx *.json *.xml);;"
            "Code (*.py *.js *.ts *.html *.css *.java *.cpp *.go);;"
            "Audio (*.mp3 *.wav *.ogg *.m4a *.aac *.flac);;"
            "Video (*.mp4 *.avi *.mov *.mkv *.wmv *.webm);;"
            "Archives (*.zip *.rar *.tar *.gz *.7z)",
        )
        if path:
            self._set_file(path)

    def _set_file(self, path: str):
        self._current_file = path
        self._canvas.update()
        self.file_selected.emit(path)


class _DropCanvas(QWidget):
    def __init__(self, zone: FileDropZone):
        super().__init__(zone)
        self._z = zone

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        z    = self._z
        W, H = self.width(), self.height()
        pad  = 6
        rect = QRectF(pad, pad, W - pad * 2, H - pad * 2)

        bg_col = qcol("#001a24" if z._drag_over else ("#001218" if z._hovering else C.PANEL))
        p.setBrush(QBrush(bg_col)); p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(rect, 6, 6)

        if z._current_file:   border_col = qcol(C.GREEN, 200)
        elif z._drag_over:    border_col = qcol(C.PRI, 230)
        elif z._hovering:     border_col = qcol(C.BORDER_B, 200)
        else:                 border_col = qcol(C.BORDER, 160)

        pen = QPen(border_col, 1.5, Qt.PenStyle.DashLine)
        pen.setDashOffset(z._dash_offset)
        p.setPen(pen); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect, 6, 6)

        if z._current_file:   self._paint_file(p, W, H)
        elif z._drag_over:    self._paint_drag_over(p, W, H)
        else:                 self._paint_idle(p, W, H, z._hovering)

        p.end()

    def _paint_idle(self, p, W, H, hover):
        cx, cy = W / 2, H / 2
        col = qcol(C.PRI_DIM if not hover else C.PRI)
        p.setPen(QPen(col, 2)); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(cx, cy - 14), QPointF(cx, cy + 4))
        p.drawLine(QPointF(cx - 8, cy - 6), QPointF(cx, cy - 14))
        p.drawLine(QPointF(cx + 8, cy - 6), QPointF(cx, cy - 14))
        p.drawLine(QPointF(cx - 14, cy + 4), QPointF(cx + 14, cy + 4))
        p.setFont(QFont("Courier New", 8))
        p.setPen(QPen(qcol(C.PRI_DIM if not hover else C.TEXT), 1))
        p.drawText(QRectF(0, cy + 8, W, 16), Qt.AlignmentFlag.AlignCenter,
                   "Drop file here  or  Click to Browse")
        p.setFont(QFont("Courier New", 7))
        p.setPen(QPen(qcol("#1a4a5a"), 1))
        p.drawText(QRectF(0, cy + 24, W, 14), Qt.AlignmentFlag.AlignCenter,
                   "Images · Video · Audio · PDF · Docs · Code · Data")

    def _paint_drag_over(self, p, W, H):
        cx, cy = W / 2, H / 2
        p.setFont(QFont("Courier New", 20))
        p.setPen(QPen(qcol(C.PRI), 1))
        p.drawText(QRectF(0, cy - 24, W, 32), Qt.AlignmentFlag.AlignCenter, "⬇")
        p.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.PRI), 1))
        p.drawText(QRectF(0, cy + 12, W, 16), Qt.AlignmentFlag.AlignCenter, "Release to load")

    def _paint_file(self, p, W, H):
        path = Path(self._z._current_file)
        cat  = _file_category(path)
        icon, icon_col = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        size_str = _fmt_size(path.stat().st_size)
        ext_str  = path.suffix.upper().lstrip(".") or "FILE"

        block_x, block_w = 10, 60
        p.setFont(QFont("Segoe UI Emoji", 22) if _OS == "Windows" else QFont("Arial", 22))
        p.setPen(QPen(qcol(icon_col), 1))
        p.drawText(QRectF(block_x, 0, block_w, H), Qt.AlignmentFlag.AlignCenter, icon)

        tx = block_x + block_w + 6
        tw = W - tx - 38

        p.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.WHITE), 1))
        name = path.name if len(path.name) <= 34 else path.name[:31] + "..."
        p.drawText(QRectF(tx, H * 0.18, tw, 16),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)

        p.setFont(QFont("Courier New", 7))
        p.setPen(QPen(qcol(C.TEXT_DIM), 1))
        p.drawText(QRectF(tx, H * 0.18 + 18, tw, 14),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"{ext_str}  ·  {size_str}")

        p.setFont(QFont("Courier New", 6))
        p.setPen(QPen(qcol("#1e5c6a"), 1))
        par = str(path.parent)
        if len(par) > 42: par = "…" + par[-41:]
        p.drawText(QRectF(tx, H * 0.18 + 34, tw, 12),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, par)

        p.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.RED, 180), 1))
        p.drawText(QRectF(W - 34, 0, 28, H), Qt.AlignmentFlag.AlignCenter, "✕")

    def mousePressEvent(self, e):
        z = self._z
        if z._current_file and e.pos().x() > self.width() - 34:
            z.clear_file()
        else:
            z.mousePressEvent(e)


class _CameraPreview(QWidget):
    """Floating overlay that briefly shows what the camera captured."""

    _W, _H = 244, 188

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            _CameraPreview {{
                background: rgba(0, 6, 10, 242);
                border: 1px solid {C.PRI};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._W)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 5, 6, 6)
        lay.setSpacing(4)

        hdr = QHBoxLayout()
        title = QLabel("◈  VISUAL INPUT")
        title.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        hdr.addWidget(title)
        hdr.addStretch()
        close_btn = QPushButton("✕")
        close_btn.setFixedSize(16, 16)
        close_btn.setFont(QFont("Courier New", 8))
        close_btn.setStyleSheet(
            f"color: {C.TEXT_DIM}; background: transparent; border: none;"
        )
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.hide)
        hdr.addWidget(close_btn)
        lay.addLayout(hdr)

        self._img_lbl = QLabel()
        self._img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img_lbl.setStyleSheet("background: transparent;")
        lay.addWidget(self._img_lbl)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

        self.hide()

    def show_frame(self, img_bytes: bytes) -> None:
        px = QPixmap()
        px.loadFromData(img_bytes)
        if not px.isNull():
            max_w = self._W - 12
            scaled = px.scaled(
                max_w, 160,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._img_lbl.setPixmap(scaled)
            self._img_lbl.setFixedSize(scaled.width(), scaled.height())
            self.adjustSize()
        self.show()
        self.raise_()
        self._timer.start(6_000)   # auto-dismiss after 6 s


class SetupOverlay(QWidget):
    done = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            SetupOverlay {{
                background: rgba(0, 6, 10, 245);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)

        detected = {"darwin": "mac", "windows": "windows"}.get(
            _OS.lower(), "linux"
        )
        self._sel_os = detected

        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 22, 30, 22)
        layout.setSpacing(8)

        def _lbl(txt, font_size=9, bold=False, color=C.PRI,
                 align=Qt.AlignmentFlag.AlignCenter):
            w = QLabel(txt)
            w.setAlignment(align)
            w.setFont(QFont("Courier New", font_size,
                            QFont.Weight.Bold if bold else QFont.Weight.Normal))
            w.setStyleSheet(f"color: {color}; background: transparent;")
            return w

        layout.addWidget(_lbl("◈  INITIALISATION REQUIRED", 13, True))
        layout.addWidget(_lbl("Configure S.H.A.V.I.S. (Shazeb's Highly Adaptive Virtual Intelligence System) before first boot.", 9, color=C.PRI_DIM))
        layout.addSpacing(6)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER};"); layout.addWidget(sep)
        layout.addSpacing(4)

        layout.addWidget(_lbl("GEMINI API KEY", 8, color=C.TEXT_DIM,
                               align=Qt.AlignmentFlag.AlignLeft))
        self._key_input = QLineEdit()
        self._key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._key_input.setPlaceholderText("AIza…")
        self._key_input.setFont(QFont("Courier New", 10))
        self._key_input.setFixedHeight(32)
        self._key_input.setStyleSheet(f"""
            QLineEdit {{
                background: #000d12; color: {C.TEXT};
                border: 1px solid {C.BORDER}; border-radius: 3px; padding: 4px 8px;
            }}
            QLineEdit:focus {{ border: 1px solid {C.PRI}; }}
        """)
        layout.addWidget(self._key_input)
        layout.addSpacing(12)

        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"color: {C.BORDER};"); layout.addWidget(sep2)
        layout.addSpacing(4)

        layout.addWidget(_lbl("OPERATING SYSTEM", 8, color=C.TEXT_DIM,
                               align=Qt.AlignmentFlag.AlignLeft))
        det_name = {"windows": "Windows", "mac": "macOS", "linux": "Linux"}[detected]
        layout.addWidget(_lbl(f"Auto-detected: {det_name}", 8, color=C.ACC2,
                               align=Qt.AlignmentFlag.AlignLeft))

        os_row = QHBoxLayout(); os_row.setSpacing(6)
        self._os_btns: dict[str, QPushButton] = {}
        for key, label in [("windows","⊞  Windows"),("mac","  macOS"),("linux","🐧  Linux")]:
            btn = QPushButton(label)
            btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
            btn.setFixedHeight(32)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _, k=key: self._sel(k))
            os_row.addWidget(btn)
            self._os_btns[key] = btn
        layout.addLayout(os_row)
        self._sel(detected)
        layout.addSpacing(12)

        init_btn = QPushButton("▸  INITIALISE SYSTEMS")
        init_btn.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        init_btn.setFixedHeight(36)
        init_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        init_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px;
            }}
            QPushButton:hover {{
                background: {C.PRI_GHO}; border: 1px solid {C.PRI};
            }}
        """)
        init_btn.clicked.connect(self._submit)
        layout.addWidget(init_btn)

    def _sel(self, key: str):
        self._sel_os = key
        pal = {"windows":(C.PRI,"#001a22"),"mac":(C.ACC2,"#1a1400"),"linux":(C.GREEN,"#001a0d")}
        for k, btn in self._os_btns.items():
            if k == key:
                fg, bg = pal[k]
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: {fg}; color: {bg};
                        border: none; border-radius: 3px; font-weight: bold;
                    }}
                """)
            else:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: #000d12; color: {C.TEXT_DIM};
                        border: 1px solid {C.BORDER}; border-radius: 3px;
                    }}
                    QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}
                """)

    def _submit(self):
        key = self._key_input.text().strip()
        if not key:
            self._key_input.setStyleSheet(
                self._key_input.styleSheet() +
                f" QLineEdit {{ border: 1px solid {C.RED}; }}"
            )
            return
        self.done.emit(key, self._sel_os)


class HueWheel(QWidget):
    """
    Circular colour picker. The user drags the handle (small white circle)
    around the wheel to choose from ALL hues. The filled circle in the centre
    is a live preview of the selected colour.
    """

    hue_picked    = pyqtSignal(str)   # while dragging (live)
    hue_committed = pyqtSignal(str)   # when the handle is released

    _RING = 16   # ring thickness (px)

    def __init__(self, initial_hex: str = DEFAULT_UI_COLOR, parent=None):
        super().__init__(parent)
        self.setFixedSize(148, 148)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hue  = 0.53
        self._drag = False
        self.set_color(initial_hex)

    # ── API ──────────────────────────────────────────────────────────────────
    def color(self) -> str:
        return QColor.fromHsvF(self._hue, 1.0, 1.0).name()

    def set_color(self, hex_str: str):
        c = QColor((hex_str or "").strip())
        if c.isValid() and c.hsvHueF() >= 0:
            self._hue = c.hsvHueF()
            self.update()

    # ── geometry helpers ─────────────────────────────────────────────────────
    def _ring_rect(self) -> QRectF:
        m = self._RING / 2 + 3
        return QRectF(self.rect()).adjusted(m, m, -m, -m)

    def _hue_from_pos(self, pos: QPointF) -> float:
        c  = QRectF(self.rect()).center()
        dx = pos.x() - c.x()
        dy = c.y() - pos.y()          # screen y goes down — flip to math axis
        ang = math.atan2(dy, dx)      # [-π, π], counter-clockwise
        return (ang / (2 * math.pi)) % 1.0

    # ── drawing ──────────────────────────────────────────────────────────────
    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect   = self._ring_rect()
        center = rect.center()

        grad = QConicalGradient(center, 0)
        for i in range(0, 361, 20):
            grad.setColorAt(i / 360.0, QColor.fromHsvF((i % 360) / 360.0, 1.0, 1.0))
        p.setPen(QPen(QBrush(grad), self._RING))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(rect)

        # centre preview circle
        preview = QColor.fromHsvF(self._hue, 1.0, 1.0)
        inner   = rect.adjusted(30, 30, -30, -30)
        p.setPen(QPen(qcol(C.BORDER_B), 1))
        p.setBrush(QBrush(preview))
        p.drawEllipse(inner)

        # draggable handle
        r   = rect.width() / 2
        ang = self._hue * 2 * math.pi
        hx  = center.x() + r * math.cos(ang)
        hy  = center.y() - r * math.sin(ang)
        p.setPen(QPen(QColor("#00060a"), 2))
        p.setBrush(QBrush(QColor("#ffffff")))
        p.drawEllipse(QPointF(hx, hy), 7.5, 7.5)
        p.end()

    # ── fare ─────────────────────────────────────────────────────────────────
    def mousePressEvent(self, e):
        self._drag = True
        self._hue  = self._hue_from_pos(e.position())
        self.update()
        self.hue_picked.emit(self.color())

    def mouseMoveEvent(self, e):
        if self._drag:
            self._hue = self._hue_from_pos(e.position())
            self.update()
            self.hue_picked.emit(self.color())

    def mouseReleaseEvent(self, e):
        if self._drag:
            self._drag = False
            self.hue_committed.emit(self.color())


class CustomizeOverlay(QWidget):
    """Floating overlay — change assistant name, user name, UI colour and voice."""

    saved = pyqtSignal(str, str, str, str)   # assistant_name, user_name, ui_color, voice
    extra_settings_requested = pyqtSignal()
    _OW, _OH = 410, 600

    def __init__(self, assistant_name="SHAVIS", user_name="",
                 ui_color=DEFAULT_UI_COLOR, voice="", parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            CustomizeOverlay {{
                background: rgba(0, 6, 10, 245);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.setSpacing(8)

        def _lbl(txt, fs=9, bold=False, color=C.PRI, align=Qt.AlignmentFlag.AlignCenter):
            w = QLabel(txt); w.setAlignment(align)
            w.setFont(QFont("Courier New", fs,
                            QFont.Weight.Bold if bold else QFont.Weight.Normal))
            w.setStyleSheet(f"color: {color}; background: transparent;")
            return w

        _fs = (f"QLineEdit {{ background: #000d12; color: {C.TEXT}; "
               f"border: 1px solid {C.BORDER}; border-radius: 3px; padding: 4px 8px; }}"
               f"QLineEdit:focus {{ border: 1px solid {C.PRI}; }}")

        lay.addWidget(_lbl("⚙  CUSTOMISE ASSISTANT", 12, True))
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        lay.addWidget(sep)

        lay.addWidget(_lbl("ASSISTANT NAME", 8, color=C.TEXT_DIM,
                            align=Qt.AlignmentFlag.AlignLeft))
        self._name_input = QLineEdit(assistant_name)
        self._name_input.setFont(QFont("Courier New", 10))
        self._name_input.setFixedHeight(32)
        self._name_input.setStyleSheet(_fs)
        lay.addWidget(self._name_input)

        lay.addSpacing(4)
        lay.addWidget(_lbl("YOUR NAME  (leave blank for default sir / efendim)", 8,
                            color=C.TEXT_DIM, align=Qt.AlignmentFlag.AlignLeft))
        self._user_input = QLineEdit(user_name)
        self._user_input.setPlaceholderText("e.g.  Tony   (leave blank for auto)")
        self._user_input.setFont(QFont("Courier New", 10))
        self._user_input.setFixedHeight(32)
        self._user_input.setStyleSheet(_fs)
        lay.addWidget(self._user_input)

        # ── Assistant voice — Gemini prebuilt voices ─────────────────────────
        # Names are language-neutral proper nouns, so the row reads the same in
        # every locale. Selecting one and applying rebuilds the Live session.
        from memory.config_manager import AVAILABLE_VOICES, DEFAULT_VOICE
        lay.addSpacing(4)
        lay.addWidget(_lbl("ASSISTANT VOICE", 8, color=C.TEXT_DIM,
                            align=Qt.AlignmentFlag.AlignLeft))
        self._sel_voice   = (voice or DEFAULT_VOICE)
        if self._sel_voice not in AVAILABLE_VOICES:
            self._sel_voice = DEFAULT_VOICE
        self._voice_btns: dict[str, QPushButton] = {}
        voice_row = QHBoxLayout(); voice_row.setSpacing(4)
        for _v in AVAILABLE_VOICES:
            b = QPushButton(_v)
            b.setCheckable(True)
            b.setFixedHeight(28)
            b.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, name=_v: self._on_voice_pick(name))
            self._voice_btns[_v] = b
            voice_row.addWidget(b)
        lay.addLayout(voice_row)
        self._refresh_voice_btns()

        # --- Theme Presets ---
        lay.addSpacing(4)
        lay.addWidget(_lbl("THEME PRESETS", 8, color=C.TEXT_DIM, align=Qt.AlignmentFlag.AlignLeft))
        theme_row = QHBoxLayout(); theme_row.setSpacing(4)
        themes = {
            "Cyan": "#00d3ff",
            "Indigo": "#6366f1",
            "Crimson": "#ef4444",
            "Emerald": "#10b981",
            "Gold": "#ffcc00",
            "White": "#ffffff"
        }
        for t_name, t_hex in themes.items():
            b = QPushButton(t_name)
            b.setFixedHeight(24)
            b.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: {t_hex};
                    border: 1px solid {t_hex}; border-radius: 3px;
                }}
                QPushButton:hover {{ background: {C.PRI_GHO}; }}
            """)
            b.clicked.connect(lambda _=False, h=t_hex: self._set_color(h))
            theme_row.addWidget(b)
        lay.addLayout(theme_row)


        # ── UI colour — colour wheel ─────────────────────────────────────────
        lay.addSpacing(4)
        clr_hdr = QHBoxLayout()
        clr_hdr.addWidget(_lbl("UI COLOUR  —  drag the handle", 8,
                               color=C.TEXT_DIM, align=Qt.AlignmentFlag.AlignLeft))
        clr_hdr.addStretch()
        df_btn = QPushButton("DEFAULT")
        df_btn.setFixedSize(64, 20)
        df_btn.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        df_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        df_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        df_btn.clicked.connect(lambda: self._set_color(DEFAULT_UI_COLOR))
        clr_hdr.addWidget(df_btn)
        ex_btn = QPushButton("🛠 EXTRA")
        ex_btn.setFixedSize(68, 20)
        ex_btn.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        ex_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ex_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px;
            }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}
        """)
        ex_btn.clicked.connect(self.extra_settings_requested.emit)
        clr_hdr.addWidget(ex_btn)
        lay.addLayout(clr_hdr)

        self._initial_color = (ui_color or DEFAULT_UI_COLOR).strip().lower()
        self._sel_color     = self._initial_color
        self.on_preview     = None   # callable(hex) — live preview; MainWindow wires it

        self._wheel = HueWheel(self._sel_color)
        wheel_row = QHBoxLayout()
        wheel_row.addStretch(); wheel_row.addWidget(self._wheel); wheel_row.addStretch()
        lay.addLayout(wheel_row)
        self._wheel.hue_picked.connect(self._on_wheel_pick)
        self._wheel.hue_committed.connect(self._on_wheel_commit)

        self._hex_input = QLineEdit(self._sel_color)
        self._hex_input.setPlaceholderText("#00d4ff   (custom hex colour)")
        self._hex_input.setFont(QFont("Courier New", 10))
        self._hex_input.setFixedHeight(28)
        self._hex_input.setStyleSheet(_fs)
        self._hex_input.textEdited.connect(self._on_hex_edited)
        lay.addWidget(self._hex_input)

        lay.addSpacing(6)
        btn_row = QHBoxLayout(); btn_row.setSpacing(8)

        save_btn = QPushButton("▸  APPLY CHANGES")
        save_btn.setFixedHeight(34)
        save_btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px;
            }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border: 1px solid {C.PRI}; }}
        """)
        save_btn.clicked.connect(self._save)
        btn_row.addWidget(save_btn)

        cancel_btn = QPushButton("CANCEL")
        cancel_btn.setFixedHeight(34)
        cancel_btn.setFont(QFont("Courier New", 9))
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        cancel_btn.clicked.connect(self._cancel)
        btn_row.addWidget(cancel_btn)
        lay.addLayout(btn_row)

    # ── voice selection ──────────────────────────────────────────────────────
    def _on_voice_pick(self, name: str):
        self._sel_voice = name
        self._refresh_voice_btns()


    def _refresh_voice_btns(self):
        """Highlight the selected voice pill; dim the rest."""
        for name, b in self._voice_btns.items():
            on = (name == self._sel_voice)
            b.setChecked(on)
            if on:
                b.setStyleSheet(f"""
                    QPushButton {{ background: {C.PRI_GHO}; color: {C.PRI};
                        border: 1px solid {C.PRI}; border-radius: 3px; }}
                """)
            else:
                b.setStyleSheet(f"""
                    QPushButton {{ background: transparent; color: {C.TEXT_MED};
                        border: 1px solid {C.BORDER}; border-radius: 3px; }}
                    QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
                """)

    # ── colour flow ──────────────────────────────────────────────────────────
    def _set_color(self, hx: str, update_wheel: bool = True, preview: bool = True):
        """Updates the selected colour; hex box + wheel stay in sync, theme is live-previewed."""
        self._sel_color = hx.strip().lower()
        self._hex_input.blockSignals(True)
        self._hex_input.setText(self._sel_color)
        self._hex_input.blockSignals(False)
        if update_wheel:
            self._wheel.set_color(self._sel_color)
        if preview and self.on_preview:
            self.on_preview(self._sel_color)

    def _on_wheel_pick(self, hx: str):
        # While dragging: update the hex box, don't apply the theme yet
        self._sel_color = hx
        self._hex_input.blockSignals(True)
        self._hex_input.setText(hx)
        self._hex_input.blockSignals(False)

    def _on_wheel_commit(self, hx: str):
        # Handle released → live-preview the whole interface
        self._set_color(hx, update_wheel=False)

    def _on_hex_edited(self, text: str):
        t = text.strip().lower()
        if t.startswith("#") and len(t) == 7:
            try:
                int(t[1:], 16)
            except ValueError:
                return
            self._set_color(t, update_wheel=True, preview=True)

    def _cancel(self):
        if hasattr(self.window(), 'hud') and hasattr(self.window().hud, 'avatar_view') and self.window().hud.avatar_view: self.window().hud.avatar_view.show()
        # If a preview was applied, revert to the colour from launch
        if self.on_preview and self._sel_color != self._initial_color:
            self.on_preview(self._initial_color)
        self.hide()

    def _save(self):
        name = self._name_input.text().strip() or "SHAVIS"
        user = self._user_input.text().strip()
        if hasattr(self.window(), 'hud') and hasattr(self.window().hud, 'avatar_view') and self.window().hud.avatar_view:
            self.window().hud.avatar_view.show()
        self.saved.emit(name, user, self._sel_color or DEFAULT_UI_COLOR, self._sel_voice)
        self.hide()

    def hideEvent(self, ev):
        if hasattr(self.window(), 'hud') and hasattr(self.window().hud, 'avatar_view') and self.window().hud.avatar_view:
            self.window().hud.avatar_view.show()
        super().hideEvent(ev)


class ExtraSettingsOverlay(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        from memory.config_manager import get_sleep_timeout, save_sleep_timeout
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"background: rgba(5, 10, 15, 245); border: 1px solid {C.PRI_DIM}; border-radius: 10px;")
        
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(20)
        shadow.setColor(QColor(C.PRI))
        shadow.setOffset(0, 0)
        self.setGraphicsEffect(shadow)
        
        lay = QVBoxLayout(self)
        lay.setContentsMargins(30, 25, 30, 25)
        
        lbl = QLabel("🛠 EXTRA HIDDEN SETTINGS")
        lbl.setFont(QFont("Courier New", 14, QFont.Weight.Bold))
        lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(lbl)
        
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.PRI_DIM}; margin: 5px 0;")
        lay.addWidget(sep)
        
        self.prompt_input = QTextEdit()
        self.prompt_input.setPlaceholderText("Override System Prompt (Premium Agentic Logic)...")
        self.prompt_input.setStyleSheet(f"background: rgba(0, 0, 0, 150); color: {C.TEXT}; border: 1px solid {C.BORDER}; border-radius: 5px; padding: 10px;")
        self.prompt_input.setFont(QFont("Courier New", 10))
        self.prompt_input.setFixedHeight(100)
        lay.addWidget(self.prompt_input)
        
        lay.addSpacing(10)
        lbl_api = QLabel("🔑 GEMINI API KEY")
        lbl_api.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        lbl_api.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        lay.addWidget(lbl_api)
        
        self.api_key_input = QLineEdit()
        self.api_key_input.setPlaceholderText("Enter Gemini API Key (starts with AIza...)")
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        self.api_key_input.setStyleSheet(f"background: rgba(0, 0, 0, 150); color: {C.TEXT}; border: 1px solid {C.BORDER}; border-radius: 5px; padding: 5px;")
        self.api_key_input.setFont(QFont("Courier New", 10))
        lay.addWidget(self.api_key_input)

        lay.addSpacing(10)
        lbl_sleep = QLabel("⏳ INACTIVITY SLEEP TIMEOUT")
        lbl_sleep.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        lbl_sleep.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        lay.addWidget(lbl_sleep)
        
        self.sleep_combo = QComboBox()
        self.sleep_combo.setStyleSheet(f"background: rgba(0, 0, 0, 150); color: {C.TEXT}; border: 1px solid {C.BORDER}; border-radius: 5px; padding: 5px;")
        self.sleep_combo.setFont(QFont("Courier New", 10))
        
        # Options and their float values in seconds
        self.sleep_options = {
            "2 minutes": 120.0,
            "5 minutes": 300.0,
            "15 minutes": 900.0,
            "30 minutes": 1800.0,
            "Never": 0.0
        }
        for opt in self.sleep_options.keys():
            self.sleep_combo.addItem(opt)
        
        current_timeout = get_sleep_timeout()
        for i, (k, v) in enumerate(self.sleep_options.items()):
            if current_timeout == v:
                self.sleep_combo.setCurrentIndex(i)
                break
        else:
            if current_timeout == 0.0:
                self.sleep_combo.setCurrentText("Never")
        
        lay.addWidget(self.sleep_combo)

        
        try:
            api_file = API_FILE
            if api_file.exists():
                data = json.loads(api_file.read_text(encoding="utf-8"))
                if "gemini_api_key" in data:
                    self.api_key_input.setText(data["gemini_api_key"])
        except Exception:
            pass
            
        def _save_api_key():
            try:
                api_file = API_FILE
                api_file.parent.mkdir(parents=True, exist_ok=True)
                data = {}
                if api_file.exists():
                    data = json.loads(api_file.read_text(encoding="utf-8"))
                data["gemini_api_key"] = self.api_key_input.text().strip()
                timeout_val = float(self.sleep_options[self.sleep_combo.currentText()])
                data["sleep_timeout"] = timeout_val
                api_file.write_text(json.dumps(data, indent=4), encoding="utf-8")
                self.hide()
            except Exception as e:
                print(f"Failed to save API key: {e}")
        
        btn_row = QHBoxLayout()
        self.close_btn = QPushButton("✕ CLOSE")
        self.close_btn.setFixedHeight(38)
        self.close_btn.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        self.close_btn.setStyleSheet(f"QPushButton {{ background: transparent; color: {C.TEXT_MED}; border: 1px solid {C.BORDER}; border-radius: 5px; }}"
                                     f"QPushButton:hover {{ background: rgba(255, 255, 255, 10); color: {C.TEXT}; border-color: {C.PRI}; }}")
        self.close_btn.clicked.connect(self.hide)
        
        self.save_btn = QPushButton("💾 SAVE")
        self.save_btn.setFixedHeight(38)
        self.save_btn.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        self.save_btn.setStyleSheet(f"QPushButton {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {C.PANEL}, stop:1 {C.PANEL2}); color: {C.PRI}; border: 1px solid {C.PRI_DIM}; border-radius: 5px; }}"
                                     f"QPushButton:hover {{ background: {C.PRI_GHO}; color: {C.TEXT}; border-color: {C.PRI}; }}")
        self.save_btn.clicked.connect(_save_api_key)
        
        btn_row.addStretch()
        btn_row.addWidget(self.close_btn)
        btn_row.addWidget(self.save_btn)
        lay.addLayout(btn_row)


class CommandPaletteOverlay(QWidget):
    """Futuristic spotlight Command Palette & Quick Launcher (Ctrl+K)."""

    _OW = 620

    def __init__(self, actions: list[dict], skill_search_cb=None, parent=None):
        super().__init__(parent)
        self._skill_search_cb = skill_search_cb
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(self._OW)
        self.setStyleSheet(f"""
            CommandPaletteOverlay {{
                background: rgba(1, 10, 18, 248);
                border: 2px solid {C.PRI};
                border-radius: 8px;
            }}
            QLineEdit {{
                background: #00121f;
                color: {C.WHITE};
                border: 1px solid {C.PRI_DIM};
                border-radius: 4px;
                padding: 8px 12px;
                font-family: 'Courier New', monospace;
                font-size: 13px;
                font-weight: bold;
            }}
            QLineEdit:focus {{
                border: 1px solid {C.PRI};
                background: #001829;
            }}
            QListWidget {{
                background: transparent;
                border: 1px solid {C.BORDER};
                border-radius: 4px;
                outline: none;
            }}
            QListWidget::item {{
                padding: 8px 10px;
                color: {C.TEXT_MED};
                border-bottom: 1px solid #062233;
                border-radius: 3px;
            }}
            QListWidget::item:hover {{
                background: #002238;
                color: {C.WHITE};
            }}
            QListWidget::item:selected {{
                background: #003354;
                color: {C.PRI};
                border: 1px solid {C.PRI};
            }}
        """)

        self._all_actions = actions
        self._filtered_actions = list(actions)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        top_row = QHBoxLayout()
        hdr = QLabel("⚡ COMMAND PALETTE & QUICK LAUNCHER")
        hdr.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        top_row.addWidget(hdr)

        esc_hint = QLabel("[ESC TO CLOSE]")
        esc_hint.setFont(QFont("Courier New", 7))
        esc_hint.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        top_row.addWidget(esc_hint, alignment=Qt.AlignmentFlag.AlignRight)
        lay.addLayout(top_row)

        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("Search 3,700+ skills, commands, apps, or themes... (e.g. 'job', 'whatsapp', 'budget', 'theme')")
        self._search_input.textChanged.connect(self._on_search)
        lay.addWidget(self._search_input)

        self._list = QListWidget()
        self._list.setFixedHeight(260)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.itemDoubleClicked.connect(self._on_item_activated)
        lay.addWidget(self._list)

        self._render_items(self._filtered_actions)
        self._search_input.setFocus()

    def _render_items(self, items):
        self._list.clear()
        for it in items:
            title = (it.get("title", "") or "")[:30]
            desc = (it.get("desc", "") or "")[:44]
            item_txt = f"{title:<30} │ {desc}"
            l_item = QListWidgetItem(item_txt)
            l_item.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
            l_item.setData(Qt.ItemDataRole.UserRole, it)
            self._list.addItem(l_item)
        if self._list.count() > 0:
            self._list.setCurrentRow(0)

    def _on_search(self, query):
        q = query.strip().lower()
        if not q:
            self._filtered_actions = list(self._all_actions)
        else:
            matches = [
                a for a in self._all_actions
                if q in a.get("title", "").lower() or q in a.get("desc", "").lower() or q in a.get("cat", "").lower()
            ]
            if self._skill_search_cb:
                try:
                    matches.extend(self._skill_search_cb(q))
                except Exception:
                    pass
            self._filtered_actions = matches
        self._render_items(self._filtered_actions)

    def _on_item_activated(self, item):
        data = item.data(Qt.ItemDataRole.UserRole)
        if data and "callback" in data and callable(data["callback"]):
            self.hide()
            data["callback"]()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
        elif event.key() == Qt.Key.Key_Down:
            cur = self._list.currentRow()
            if cur < self._list.count() - 1:
                self._list.setCurrentRow(cur + 1)
        elif event.key() == Qt.Key.Key_Up:
            cur = self._list.currentRow()
            if cur > 0:
                self._list.setCurrentRow(cur - 1)
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            cur_item = self._list.currentItem()
            if cur_item:
                self._on_item_activated(cur_item)
        else:
            super().keyPressEvent(event)


class PluginManagerOverlay(QWidget):
    """Floating overlay — scrollable plugin list with per-plugin ON/OFF toggles."""

    _OW = 610

    def __init__(self, plugins: list[dict], parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            PluginManagerOverlay {{
                background: {C.PANEL};
                border: 1px solid {C.BORDER_B};
                border-radius: 12px;
            }}
        """)
        self.setFixedWidth(self._OW)
        max_h = min(560, max(320, parent.height() - 48)) if parent is not None else 540
        self.setFixedHeight(max_h)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(8)

        hdr_row = QHBoxLayout()
        hdr = QLabel("🧩  PLUGIN MANAGER")
        hdr.setFont(QFont("Courier New", 11, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        hdr_row.addWidget(hdr)
        hdr_row.addStretch()
        cnt = QLabel(f"{len(plugins)} LOADED")
        cnt.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        cnt.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        hdr_row.addWidget(cnt)
        lay.addLayout(hdr_row)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        lay.addWidget(sep)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"""
            QScrollArea {{ background: transparent; border: none; }}
            QScrollArea > QWidget > QWidget {{ background: transparent; }}
            QScrollBar:vertical {{
                background: transparent; width: 6px; margin: 0;
            }}
            QScrollBar::handle:vertical {{
                background: {C.BORDER_B}; border-radius: 3px; min-height: 24px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        """)
        container = QWidget()
        body = QVBoxLayout(container)
        body.setContentsMargins(0, 2, 6, 2)
        body.setSpacing(6)

        if not plugins:
            empty = QLabel("No plugins found in /plugins.")
            empty.setFont(QFont("Courier New", 8))
            empty.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
            body.addWidget(empty)
        else:
            sorted_plugins = sorted(
                plugins,
                key=lambda x: (not bool(x.get("valid")), not bool(x.get("enabled")), str(x.get("name", "")).lower()),
            )
            for p in sorted_plugins:
                body.addLayout(self._build_row(p))
        body.addStretch()
        scroll.setWidget(container)
        lay.addWidget(scroll, stretch=1)

        close_btn = QPushButton("CLOSE")
        close_btn.setFixedHeight(32)
        close_btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL2}; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 6px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        close_btn.clicked.connect(self.hide)
        lay.addWidget(close_btn)

    def _build_row(self, p: dict) -> QHBoxLayout:
        row = QHBoxLayout(); row.setSpacing(6)

        pretty = " ".join(part.capitalize() for part in str(p["name"]).replace("_", " ").split())
        label_text = pretty if p["valid"] else f"{pretty}  (⚠ {p['file']})"
        lbl = QLabel(label_text)
        lbl.setFont(QFont("Courier New", 8))
        lbl.setStyleSheet(f"color: {C.TEXT if p['valid'] else C.TEXT_DIM}; background: transparent;")
        lbl.setToolTip(p["description"] if p["valid"] else p["error"])
        lbl.setWordWrap(False)
        row.addWidget(lbl, stretch=1)

        btn = QPushButton()
        btn.setFixedSize(72, 24)
        btn.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        if not p["valid"]:
            btn.setText("BROKEN")
            btn.setEnabled(False)
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: {C.TEXT_DIM};
                    border: 1px solid {C.BORDER}; border-radius: 3px;
                }}
            """)
        else:
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._style_toggle(btn, p["enabled"])
            btn.clicked.connect(lambda _, name=p["name"], b=btn: self._toggle(name, b))
        row.addWidget(btn)
        return row

    def _style_toggle(self, btn: QPushButton, enabled: bool):
        if enabled:
            btn.setText("ON")
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: #001a08; color: {C.GREEN};
                    border: 1px solid {C.GREEN_D}; border-radius: 3px;
                }}
                QPushButton:hover {{ background: #002010; }}
            """)
        else:
            btn.setText("OFF")
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: {C.TEXT_DIM};
                    border: 1px solid {C.BORDER}; border-radius: 3px;
                }}
                QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
            """)

    def _toggle(self, name: str, btn: QPushButton):
        from memory.config_manager import get_plugin_enabled, save_plugin_enabled
        new_val = not get_plugin_enabled(name)
        save_plugin_enabled(name, new_val)
        self._style_toggle(btn, new_val)


class _HudOverlay(QWidget):
    """Base for the floating panels placed by hand over the HUD.

    They are children of the central widget but sit in no layout, so Qt never
    invalidates the region they occupy when they hide or shrink: the HUD keeps
    painting around them and their last frame stays on screen as a ghost. Any
    overlay positioned with _centre_overlay needs this."""

    def hideEvent(self, e):
        p = self.parentWidget()
        if p is not None:
            # Repaint exactly what we were covering, before we stop covering it.
            p.update(self.geometry())
        super().hideEvent(e)

    def closeEvent(self, e):
        p = self.parentWidget()
        if p is not None:
            p.update(self.geometry())
        super().closeEvent(e)


class OtaUpdateOverlay(_HudOverlay):
    """Floating OTA update prompt supporting Yes/No, Skip Version, and Never Ask Again."""

    _prog_sig = pyqtSignal(int, int, str)
    _done_sig = pyqtSignal(object)
    _OW = 560

    def __init__(self, info: dict, on_log=None, parent=None):
        super().__init__(parent)
        self._info = dict(info or {})
        self._on_log = on_log
        self._updating = False
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            OtaUpdateOverlay {{
                background: {C.PANEL};
                border: 1px solid {C.PRI};
                border-top: 2px solid {C.GREEN};
                border-radius: 14px;
            }}
            QCheckBox {{
                color: {C.TEXT};
                background: transparent;
                spacing: 8px;
                font-family: 'Segoe UI', system-ui, sans-serif;
                font-size: 11px;
            }}
            QCheckBox::indicator {{
                width: 15px; height: 15px;
                border: 1px solid {C.BORDER_B};
                border-radius: 3px;
                background: {C.DARK};
            }}
            QCheckBox::indicator:checked {{
                background: {C.PRI};
                border-color: {C.PRI};
            }}
        """)
        self.setFixedWidth(self._OW)

        cur_v = self._info.get("current_version", "?")
        lat_v = self._info.get("latest_version", "?")
        mode = str(self._info.get("mode") or "portable").upper()
        repo_url = self._info.get("repo_url") or "https://github.com/shazeb-s-a-k/SHAVIS.git"
        notes = (self._info.get("release_notes") or "").strip() or "New SHAVIS release available."

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(10)

        top = QHBoxLayout()
        hdr = QLabel("🚀  UPDATE AVAILABLE")
        hdr.setFont(QFont("Segoe UI" if _OS == "Windows" else "Courier New", 11, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        top.addWidget(hdr)
        top.addStretch()
        badge = QLabel(f"v{cur_v} → v{lat_v} · {mode}")
        badge.setFont(QFont("Consolas" if _OS == "Windows" else "Courier New", 8, QFont.Weight.Bold))
        badge.setStyleSheet(
            f"color: {C.GREEN}; background: rgba(16, 240, 160, 0.12); "
            f"border: 1px solid {C.GREEN_D}; border-radius: 10px; padding: 3px 10px;"
        )
        top.addWidget(badge)
        lay.addLayout(top)

        repo_lbl = QLabel(f"Source: {repo_url}")
        repo_lbl.setFont(QFont("Consolas" if _OS == "Windows" else "Courier New", 8))
        repo_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        lay.addWidget(repo_lbl)

        self._notes_box = QTextEdit()
        self._notes_box.setReadOnly(True)
        self._notes_box.setFixedHeight(140)
        self._notes_box.setPlainText(notes)
        self._notes_box.setFont(QFont("Segoe UI" if _OS == "Windows" else "Courier New", 9))
        self._notes_box.setStyleSheet(f"""
            QTextEdit {{
                background: {C.DARK}; color: {C.TEXT};
                border: 1px solid {C.BORDER}; border-radius: 8px; padding: 8px;
            }}
        """)
        lay.addWidget(self._notes_box)

        self._skip_chk = QCheckBox(f"Skip this version (v{lat_v})")
        self._never_chk = QCheckBox("Never ask for updates automatically")
        self._never_chk.toggled.connect(lambda on: self._skip_chk.setEnabled(not on))
        lay.addWidget(self._skip_chk)
        lay.addWidget(self._never_chk)

        self._prog_lbl = QLabel("")
        self._prog_lbl.setFont(QFont("Consolas" if _OS == "Windows" else "Courier New", 8))
        self._prog_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        self._prog_lbl.hide()
        lay.addWidget(self._prog_lbl)

        self._prog_bar = QProgressBar()
        self._prog_bar.setFixedHeight(10)
        self._prog_bar.setRange(0, 100)
        self._prog_bar.setTextVisible(False)
        self._prog_bar.setStyleSheet(f"""
            QProgressBar {{
                background: {C.DARK}; border: 1px solid {C.BORDER}; border-radius: 5px;
            }}
            QProgressBar::chunk {{
                background: {C.GREEN}; border-radius: 4px;
            }}
        """)
        self._prog_bar.hide()
        lay.addWidget(self._prog_bar)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        self._no_btn = QPushButton("NO / NOT NOW")
        self._no_btn.setFixedHeight(34)
        self._no_btn.setFont(QFont("Segoe UI" if _OS == "Windows" else "Courier New", 9, QFont.Weight.Bold))
        self._no_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._no_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL2}; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 8px; padding: 0 14px;
            }}
            QPushButton:hover {{ color: {C.WHITE}; border-color: {C.BORDER_B}; }}
        """)
        self._no_btn.clicked.connect(self._on_no)
        btns.addWidget(self._no_btn)

        self._yes_btn = QPushButton("⬇  YES, UPDATE NOW")
        self._yes_btn.setFixedHeight(34)
        self._yes_btn.setFont(QFont("Segoe UI" if _OS == "Windows" else "Courier New", 9, QFont.Weight.Bold))
        self._yes_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._yes_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(16, 240, 160, 0.14); color: {C.GREEN};
                border: 1px solid {C.GREEN}; border-radius: 8px; padding: 0 16px;
            }}
            QPushButton:hover {{ background: rgba(16, 240, 160, 0.28); color: {C.WHITE}; }}
        """)
        self._yes_btn.clicked.connect(self._on_yes)
        btns.addWidget(self._yes_btn, stretch=1)
        lay.addLayout(btns)

        self._prog_sig.connect(self._on_progress)
        self._done_sig.connect(self._on_done)
        self.adjustSize()

    def _on_no(self):
        if self._updating:
            return
        from memory.config_manager import save_ota_enabled, save_ota_skipped_version
        lat_v = str(self._info.get("latest_version") or "").strip()
        if self._never_chk.isChecked():
            save_ota_enabled(False)
            if self._on_log:
                self._on_log("OTA: Automatic update prompts disabled (you can still check via Controls → Check Updates).")
        elif self._skip_chk.isChecked() and lat_v:
            save_ota_skipped_version(lat_v)
            if self._on_log:
                self._on_log(f"OTA: Skipped SHAVIS v{lat_v}.")
        self.hide()

    def _on_yes(self):
        if self._updating:
            return
        self._updating = True
        self._yes_btn.setEnabled(False)
        self._no_btn.setEnabled(False)
        self._skip_chk.setEnabled(False)
        self._never_chk.setEnabled(False)
        self._prog_lbl.setText("Starting download...")
        self._prog_lbl.show()
        self._prog_bar.setValue(0)
        self._prog_bar.show()
        self.adjustSize()

        def _worker():
            try:
                from core.ota_updater import download_and_apply_update
                res = download_and_apply_update(
                    self._info,
                    progress_cb=lambda done, tot, msg: self._prog_sig.emit(int(done), int(tot), str(msg)),
                )
            except Exception as e:
                res = {"ok": False, "restart_needed": False, "message": f"Update error: {e}"}
            self._done_sig.emit(res)

        threading.Thread(target=_worker, daemon=True, name="ota-apply").start()

    def _on_progress(self, done: int, total: int, msg: str):
        if total > 0:
            pct = max(0, min(100, int((done * 100) / total)))
            self._prog_bar.setValue(pct)
            if total > 1024 * 1024:
                self._prog_lbl.setText(f"{msg}  {done / (1024*1024):.1f} / {total / (1024*1024):.1f} MB ({pct}%)")
            else:
                self._prog_lbl.setText(f"{msg}  ({pct}%)")
        else:
            self._prog_lbl.setText(msg)

    def _on_done(self, res: dict):
        ok = bool(res.get("ok"))
        msg = str(res.get("message") or "")
        self._prog_lbl.setText(msg)
        if self._on_log and msg:
            self._on_log(f"OTA: {msg}")
        if ok and res.get("restart_needed"):
            self._prog_bar.setValue(100)
            QTimer.singleShot(400, lambda: os._exit(0))
            return
        self._updating = False
        self._yes_btn.setEnabled(not ok)
        self._no_btn.setEnabled(True)
        self._no_btn.setText("CLOSE" if ok else "DISMISS")


class AboutOverlay(_HudOverlay):
    """Professional About & Creator profile card with clickable social/repo links."""

    _OW = 610

    def __init__(self, on_check_updates=None, parent=None):
        super().__init__(parent)
        self._on_check_updates = on_check_updates
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            AboutOverlay {{
                background: {C.PANEL};
                border: 1px solid {C.BORDER_B};
                border-top: 2px solid {C.PRI};
                border-radius: 14px;
            }}
        """)
        self.setFixedWidth(self._OW)

        try:
            from core.ota_updater import detect_install_mode, get_current_version, get_repo_url
            ver = get_current_version()
            mode = detect_install_mode().upper()
            repo = get_repo_url()
        except Exception:
            ver, mode, repo = "2.1.1-si", "PORTABLE", "https://github.com/shazeb-s-a-k/SHAVIS.git"

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("✦  ABOUT S.H.A.V.I.S. SI")
        title.setFont(QFont("Segoe UI" if _OS == "Windows" else "Courier New", 12, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        top.addWidget(title)
        top.addStretch()
        ver_pill = QLabel(f"v{ver} · {mode}")
        ver_pill.setFont(QFont("Consolas" if _OS == "Windows" else "Courier New", 8, QFont.Weight.Bold))
        ver_pill.setStyleSheet(
            f"color: {C.PRI}; background: {C.PRI_GHO}; border: 1px solid {C.BORDER_B}; "
            f"border-radius: 10px; padding: 3px 10px;"
        )
        top.addWidget(ver_pill)
        lay.addLayout(top)

        sub = QLabel(
            "Shazeb's Highly Adaptive Virtual Intelligence System — Real-time Gemini Live voice & vision assistant, "
            "3D WebGL avatar, WIA scanner reading, and 3,800+ skill hub."
        )
        sub.setWordWrap(True)
        sub.setFont(QFont("Segoe UI" if _OS == "Windows" else "Courier New", 9))
        sub.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        lay.addWidget(sub)

        card = QFrame()
        card.setStyleSheet(f"QFrame {{ background: {C.DARK}; border: 1px solid {C.BORDER}; border-radius: 10px; }}")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(8)

        dev_hdr = QLabel("CREATOR & LEAD ENGINEER")
        dev_hdr.setFont(QFont("Consolas" if _OS == "Windows" else "Courier New", 8, QFont.Weight.Bold))
        dev_hdr.setStyleSheet(f"color: {C.PRI}; background: transparent; border: none;")
        cl.addWidget(dev_hdr)

        dev_name = QLabel("Shazeb Anwar Khan")
        dev_name.setFont(QFont("Segoe UI" if _OS == "Windows" else "Courier New", 11, QFont.Weight.Bold))
        dev_name.setStyleSheet(f"color: {C.WHITE}; background: transparent; border: none;")
        cl.addWidget(dev_name)

        from PyQt6.QtGui import QDesktopServices
        links_row = QHBoxLayout()
        links_row.setSpacing(8)
        for label, url in (
            ("GitHub · shazeb-s-a-k", "https://github.com/shazeb-s-a-k"),
            ("LinkedIn · shazeb-anwar-khan", "https://www.linkedin.com/in/shazeb-anwar-khan"),
            ("Instagram · @shazeb_s_a_k", "https://www.instagram.com/shazeb_s_a_k/"),
        ):
            b = QPushButton(label)
            b.setFixedHeight(30)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFont(QFont("Segoe UI" if _OS == "Windows" else "Courier New", 8, QFont.Weight.Bold))
            b.setStyleSheet(f"""
                QPushButton {{
                    background: {C.PANEL2}; color: {C.PRI};
                    border: 1px solid {C.BORDER_B}; border-radius: 7px; padding: 0 10px;
                }}
                QPushButton:hover {{ background: {C.PRI_GHO}; color: {C.WHITE}; border-color: {C.PRI}; }}
            """)
            b.clicked.connect(lambda _=False, u=url: QDesktopServices.openUrl(QUrl(u)))
            links_row.addWidget(b)
        cl.addLayout(links_row)

        repo_lbl = QLabel(f"Repo: {repo}")
        repo_lbl.setFont(QFont("Consolas" if _OS == "Windows" else "Courier New", 8))
        repo_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; border: none;")
        cl.addWidget(repo_lbl)
        lay.addWidget(card)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        if callable(self._on_check_updates):
            upd = QPushButton("🔄  CHECK UPDATES")
            upd.setFixedHeight(32)
            upd.setCursor(Qt.CursorShape.PointingHandCursor)
            upd.setFont(QFont("Segoe UI" if _OS == "Windows" else "Courier New", 8, QFont.Weight.Bold))
            upd.setStyleSheet(f"""
                QPushButton {{
                    background: rgba(16, 240, 160, 0.12); color: {C.GREEN};
                    border: 1px solid {C.GREEN_D}; border-radius: 7px; padding: 0 12px;
                }}
                QPushButton:hover {{ background: rgba(16, 240, 160, 0.25); color: {C.WHITE}; }}
            """)
            upd.clicked.connect(lambda: (self.hide(), self._on_check_updates()))
            btn_row.addWidget(upd)
        close_btn = QPushButton("CLOSE")
        close_btn.setFixedHeight(32)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setFont(QFont("Segoe UI" if _OS == "Windows" else "Courier New", 8, QFont.Weight.Bold))
        close_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL2}; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 7px; padding: 0 14px;
            }}
            QPushButton:hover {{ color: {C.WHITE}; border-color: {C.BORDER_B}; }}
        """)
        close_btn.clicked.connect(self.hide)
        btn_row.addWidget(close_btn, stretch=1)
        lay.addLayout(btn_row)
        self.adjustSize()


class ConfirmBanner(_HudOverlay):
    """The gate in front of an action that cannot be taken back.

    The old confirmation was a tool parameter the model filled in itself, which
    means it confirmed its own shutdown requests. This is the interface asking,
    and the answer travels from a human finger to core/confirm.py without the
    model in the loop. Nothing blocks while it is up: the assistant keeps
    talking, so this costs no latency — unlike the old gate, which spent two
    tool round trips on every power command."""

    answered = pyqtSignal(bool)
    _OW = 430

    def __init__(self, title: str, detail: str, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            ConfirmBanner {{
                background: rgba(14, 3, 0, 250);
                border: 1px solid {C.ACC};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._OW)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(8)

        hdr = QLabel("⚠  CONFIRM")
        hdr.setFont(QFont("Courier New", 11, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.ACC}; background: transparent;")
        lay.addWidget(hdr)

        ttl = QLabel(title)
        ttl.setWordWrap(True)
        ttl.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        ttl.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        lay.addWidget(ttl)

        if detail:
            dtl = QLabel(detail)
            dtl.setWordWrap(True)
            dtl.setFont(QFont("Courier New", 8))
            dtl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
            lay.addWidget(dtl)

        row = QHBoxLayout(); row.setSpacing(8)

        yes = QPushButton("▸  CONFIRM")
        yes.setFixedHeight(32)
        yes.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        yes.setCursor(Qt.CursorShape.PointingHandCursor)
        yes.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.ACC};
                border: 1px solid {C.ACC}; border-radius: 3px; }}
            QPushButton:hover {{ background: rgba(255,107,0,40); }}
        """)
        yes.clicked.connect(lambda: self.answered.emit(True))
        row.addWidget(yes)

        no = QPushButton("CANCEL")
        no.setFixedHeight(32)
        no.setFont(QFont("Courier New", 9))
        no.setCursor(Qt.CursorShape.PointingHandCursor)
        no.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px; }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        no.clicked.connect(lambda: self.answered.emit(False))
        row.addWidget(no)
        lay.addLayout(row)

        # Default focus on CANCEL: if someone hits Enter without reading, the
        # safe answer wins.
        no.setDefault(True)
        no.setFocus()


class _MicMeterWidget(QWidget):
    """Dual real-time VU meter showing Raw Input dBFS vs Boosted Output dBFS."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(46)
        self._raw_db = -60.0
        self._out_db = -60.0
        self._peak_db = -60.0
        self._gate_norm = 0.0
        self._clipped = False
        self._gate_open = True

    def set_levels(self, raw_db: float, out_db: float, gate_rms: float = 0.0,
                   clipped: bool = False, gate_open: bool = True) -> None:
        self._raw_db = max(-60.0, min(0.0, float(raw_db)))
        self._out_db = max(-60.0, min(0.0, float(out_db)))
        if self._out_db > self._peak_db:
            self._peak_db = self._out_db
        else:
            self._peak_db = max(self._out_db, self._peak_db - 0.9)
        if gate_rms > 0.0:
            gdb = max(-60.0, min(0.0, 20.0 * math.log10(gate_rms)))
            self._gate_norm = (gdb + 60.0) / 60.0
        else:
            self._gate_norm = 0.0
        self._clipped = bool(clipped)
        self._gate_open = bool(gate_open)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        p.fillRect(self.rect(), QColor("#030a10"))
        p.setPen(QPen(QColor(C.BORDER), 1))
        p.drawRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), 4, 4)

        lbl_w = 56
        bar_x = lbl_w + 4
        bar_w = max(20, W - bar_x - 10)

        def _draw_row(y: int, h: int, label: str, db_val: float, is_out: bool):
            p.setPen(QColor(C.TEXT_DIM))
            p.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
            p.drawText(QRectF(6, y, lbl_w - 4, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
            p.fillRect(QRectF(bar_x, y + 3, bar_w, h - 6), QColor("#091620"))
            norm = max(0.0, min(1.0, (db_val + 60.0) / 60.0))
            fill_w = norm * bar_w
            if fill_w > 0.5:
                if is_out:
                    grad = QLinearGradient(bar_x, 0, bar_x + bar_w, 0)
                    grad.setColorAt(0.0, QColor("#00c88a"))
                    grad.setColorAt(0.72, QColor("#00e5ff"))
                    grad.setColorAt(0.88, QColor("#ffcc00"))
                    grad.setColorAt(1.0, QColor("#ff3355"))
                    p.fillRect(QRectF(bar_x, y + 3, fill_w, h - 6), QBrush(grad))
                else:
                    p.fillRect(QRectF(bar_x, y + 3, fill_w, h - 6), QColor(C.PRI_DIM))
            if not is_out and self._gate_norm > 0.01:
                gx = bar_x + self._gate_norm * bar_w
                p.setPen(QPen(QColor("#ffcc00"), 1.6))
                p.drawLine(QLineF(gx, y + 1, gx, y + h - 1))
            if is_out:
                pnorm = max(0.0, min(1.0, (self._peak_db + 60.0) / 60.0))
                px = bar_x + pnorm * bar_w
                p.setPen(QPen(QColor("#ff3355" if self._clipped else "#ffffff"), 1.5))
                p.drawLine(QLineF(px, y + 2, px, y + h - 2))

        _draw_row(4, 18, "RAW IN", self._raw_db, False)
        _draw_row(24, 18, "BOOSTED", self._out_db, True)
        p.end()


class AudioDeviceOverlay(_HudOverlay):
    """Audio Device Picker + Live Mic Calibration & DSP Boost Studio."""

    picked = pyqtSignal()
    dsp_changed = pyqtSignal(dict)
    test_pause_changed = pyqtSignal(bool)
    _OW = 610

    def __init__(self, parent=None):
        super().__init__(parent)
        from core.audio_devices import list_devices, DEFAULT_LABEL
        from core.mic_dsp import MIC_PRESETS, MicProcessor, analyze_calibration, linear_to_db
        from memory.config_manager import get_input_device, get_output_device, get_mic_profile

        self._MIC_PRESETS = MIC_PRESETS
        self._MicProcessor = MicProcessor
        self._analyze_calibration = analyze_calibration
        self._linear_to_db = linear_to_db
        self._DEFAULT_LABEL = DEFAULT_LABEL

        self._test_stream = None
        self._test_proc = MicProcessor(**get_mic_profile())
        self._calib_mode = None
        self._calib_started = 0.0
        self._calib_noise_blocks = []
        self._calib_speech_blocks = []
        self._loopback_blocks = []
        self._meter_timer = QTimer(self)
        self._meter_timer.setInterval(45)
        self._meter_timer.timeout.connect(self._on_meter_tick)

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            AudioDeviceOverlay {{
                background: rgba(0, 6, 10, 248);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._OW)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(6)

        hdr = QLabel("🎙  AUDIO & MIC CALIBRATION STUDIO")
        hdr.setFont(QFont("Courier New", 11, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        lay.addWidget(hdr)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 1px 0;")
        lay.addWidget(sep)

        _combo_css = (
            f"QComboBox {{ background: #000d12; color: {C.TEXT}; "
            f"border: 1px solid {C.BORDER}; border-radius: 3px; padding: 3px 8px; }}"
            f"QComboBox:hover {{ border-color: {C.BORDER_B}; }}"
            f"QComboBox QAbstractItemView {{ background: #000d12; color: {C.TEXT}; "
            f"selection-background-color: {C.PRI_GHO}; border: 1px solid {C.BORDER}; }}"
        )
        _btn_small = (
            f"QPushButton {{ background: #001018; color: {C.TEXT_MED}; border: 1px solid {C.BORDER}; "
            f"border-radius: 3px; padding: 3px 7px; font-family: 'Courier New'; font-size: 9px; }}"
            f"QPushButton:hover {{ color: {C.PRI}; border-color: {C.PRI}; background: {C.PRI_GHO}; }}"
        )
        _slider_css = (
            f"QSlider::groove:horizontal {{ background: #071620; height: 6px; border-radius: 3px; }}"
            f"QSlider::sub-page:horizontal {{ background: {C.PRI}; border-radius: 3px; }}"
            f"QSlider::handle:horizontal {{ background: #e6fbff; border: 1px solid {C.PRI}; "
            f"width: 14px; height: 14px; margin: -4px 0; border-radius: 7px; }}"
        )
        _chk_css = (
            f"QCheckBox {{ color: {C.TEXT}; font-family: 'Courier New'; font-size: 10px; background: transparent; spacing: 6px; }}"
            f"QCheckBox::indicator {{ width: 13px; height: 13px; border: 1px solid {C.BORDER_B}; border-radius: 2px; background: #030d14; }}"
            f"QCheckBox::indicator:checked {{ background: {C.PRI}; border-color: {C.PRI}; }}"
        )

        cap_in = QLabel("MICROPHONE — select webcam, headset, or condenser mic")
        cap_in.setFont(QFont("Courier New", 8))
        cap_in.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        lay.addWidget(cap_in)

        in_row = QHBoxLayout(); in_row.setSpacing(6)
        self._in_box = QComboBox()
        self._in_box.setFont(QFont("Courier New", 9))
        self._in_box.setFixedHeight(28)
        self._in_box.setStyleSheet(_combo_css)
        in_row.addWidget(self._in_box, 1)

        self._refresh_btn = QPushButton("↻ REFRESH")
        self._refresh_btn.setFixedHeight(28)
        self._refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_btn.setStyleSheet(_btn_small)
        self._refresh_btn.clicked.connect(lambda: self._populate_devices(refresh=True))
        in_row.addWidget(self._refresh_btn)
        lay.addLayout(in_row)

        cap_out = QLabel("SPEAKERS — output playback device")
        cap_out.setFont(QFont("Courier New", 8))
        cap_out.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        lay.addWidget(cap_out)
        self._out_box = QComboBox()
        self._out_box.setFont(QFont("Courier New", 9))
        self._out_box.setFixedHeight(28)
        self._out_box.setStyleSheet(_combo_css)
        lay.addWidget(self._out_box)

        self._populate_devices(refresh=False)
        self._in_box.currentIndexChanged.connect(self._on_input_device_switched)

        preset_lbl = QLabel("MIC PROFILE PRESETS (or tune sliders below)")
        preset_lbl.setFont(QFont("Courier New", 8))
        preset_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; margin-top: 2px;")
        lay.addWidget(preset_lbl)

        p_row = QHBoxLayout(); p_row.setSpacing(5)
        for pkey, pinfo in self._MIC_PRESETS.items():
            b = QPushButton(pinfo["label"].split(" (")[0])
            b.setFixedHeight(24)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(_btn_small)
            b.setToolTip(pinfo["label"])
            b.clicked.connect(lambda _c=False, k=pkey: self._apply_preset(k))
            p_row.addWidget(b, 1)
        lay.addLayout(p_row)

        self._meter = _MicMeterWidget(self)
        lay.addWidget(self._meter)

        self._telem_lbl = QLabel("Raw: -- dBFS  ->  Boosted: -- dBFS  |  Gain: 1.0x (+0.0 dB)")
        self._telem_lbl.setFont(QFont("Courier New", 8))
        self._telem_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        lay.addWidget(self._telem_lbl)

        boost_hdr = QHBoxLayout()
        lbl_b = QLabel("MIC BOOST (PRE-AMP GAIN)")
        lbl_b.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        lbl_b.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        self._boost_val_lbl = QLabel("1.0x (+0.0 dB)")
        self._boost_val_lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        self._boost_val_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        boost_hdr.addWidget(lbl_b); boost_hdr.addStretch(); boost_hdr.addWidget(self._boost_val_lbl)
        lay.addLayout(boost_hdr)

        self._boost_slider = QSlider(Qt.Orientation.Horizontal)
        self._boost_slider.setRange(5, 120)
        self._boost_slider.setStyleSheet(_slider_css)
        self._boost_slider.valueChanged.connect(self._on_dsp_ui_changed)
        lay.addWidget(self._boost_slider)

        gate_hdr = QHBoxLayout()
        lbl_g = QLabel("NOISE GATE / FAN SQUELCH")
        lbl_g.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        lbl_g.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        self._gate_val_lbl = QLabel("Off (0.0%)")
        self._gate_val_lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        self._gate_val_lbl.setStyleSheet(f"color: #ffcc00; background: transparent;")
        gate_hdr.addWidget(lbl_g); gate_hdr.addStretch(); gate_hdr.addWidget(self._gate_val_lbl)
        lay.addLayout(gate_hdr)

        self._gate_slider = QSlider(Qt.Orientation.Horizontal)
        self._gate_slider.setRange(0, 40)
        self._gate_slider.setStyleSheet(_slider_css)
        self._gate_slider.valueChanged.connect(self._on_dsp_ui_changed)
        lay.addWidget(self._gate_slider)

        self._agc_chk = QCheckBox("Auto Gain Control (AGC) — auto-lifts distant/quiet speech")
        self._agc_chk.setStyleSheet(_chk_css)
        self._agc_chk.toggled.connect(self._on_dsp_ui_changed)
        lay.addWidget(self._agc_chk)

        dsp_row = QHBoxLayout(); dsp_row.setSpacing(12)
        self._hpf_chk = QCheckBox("80 Hz Fan/Rumble Filter")
        self._hpf_chk.setStyleSheet(_chk_css)
        self._hpf_chk.toggled.connect(self._on_dsp_ui_changed)
        self._lim_chk = QCheckBox("Soft Peak Limiter (anti-clip)")
        self._lim_chk.setStyleSheet(_chk_css)
        self._lim_chk.toggled.connect(self._on_dsp_ui_changed)
        dsp_row.addWidget(self._hpf_chk); dsp_row.addWidget(self._lim_chk)
        lay.addLayout(dsp_row)

        tools_row = QHBoxLayout(); tools_row.setSpacing(6)
        self._test_btn = QPushButton("🎙  LIVE TEST")
        self._test_btn.setFixedHeight(28)
        self._test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._test_btn.setStyleSheet(_btn_small)
        self._test_btn.clicked.connect(self._toggle_live_test)
        tools_row.addWidget(self._test_btn, 1)

        self._cal_btn = QPushButton("✨  AUTO-CALIBRATE (4s)")
        self._cal_btn.setFixedHeight(28)
        self._cal_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cal_btn.setStyleSheet(
            f"QPushButton {{ background: rgba(0, 229, 255, 18); color: {C.PRI}; "
            f"border: 1px solid {C.PRI_DIM}; border-radius: 3px; font-family: 'Courier New'; font-size: 9px; font-weight: bold; }}"
            f"QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}"
        )
        self._cal_btn.clicked.connect(self._start_auto_calibrate)
        tools_row.addWidget(self._cal_btn, 1)

        self._loop_btn = QPushButton("🔊  3s HEAR MIC")
        self._loop_btn.setFixedHeight(28)
        self._loop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._loop_btn.setStyleSheet(_btn_small)
        self._loop_btn.clicked.connect(self._start_loopback_test)
        tools_row.addWidget(self._loop_btn, 1)
        lay.addLayout(tools_row)

        self._status_lbl = QLabel("Tip: Webcam/laptop mics usually need 4.0x–7.0x boost + AGC; condenser mics work best at 1.0x.")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setFont(QFont("Courier New", 7))
        self._status_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        lay.addWidget(self._status_lbl)

        self._load_profile_into_ui(get_mic_profile())

        wa_sep = QFrame(); wa_sep.setFrameShape(QFrame.Shape.HLine)
        wa_sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        lay.addWidget(wa_sep)

        wa_hdr = QLabel("📞  WHATSAPP CALL AUDIO ROUTING (OPTIONAL VIRTUAL CABLE / VOICEMEETER)")
        wa_hdr.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        wa_hdr.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        lay.addWidget(wa_hdr)

        wa_row = QHBoxLayout(); wa_row.setSpacing(6)
        wa_out_col = QVBoxLayout(); wa_out_col.setSpacing(2)
        wa_out_lbl = QLabel("CALL VOICE OUTPUT (TO CALLER)")
        wa_out_lbl.setFont(QFont("Courier New", 7))
        wa_out_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        wa_out_col.addWidget(wa_out_lbl)
        self._wa_out_box = QComboBox()
        self._wa_out_box.setFont(QFont("Courier New", 8))
        self._wa_out_box.setFixedHeight(26)
        self._wa_out_box.setStyleSheet(_combo_css)
        wa_out_col.addWidget(self._wa_out_box)
        wa_row.addLayout(wa_out_col, 1)

        wa_in_col = QVBoxLayout(); wa_in_col.setSpacing(2)
        wa_in_lbl = QLabel("CALL REPLY LISTENER (FROM CALLER)")
        wa_in_lbl.setFont(QFont("Courier New", 7))
        wa_in_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        wa_in_col.addWidget(wa_in_lbl)
        self._wa_in_box = QComboBox()
        self._wa_in_box.setFont(QFont("Courier New", 8))
        self._wa_in_box.setFixedHeight(26)
        self._wa_in_box.setStyleSheet(_combo_css)
        wa_in_col.addWidget(self._wa_in_box)
        wa_row.addLayout(wa_in_col, 1)
        lay.addLayout(wa_row)

        self._wa_hangup_chk = QCheckBox("Auto-hangup WhatsApp call after delivering spoken message")
        self._wa_hangup_chk.setStyleSheet(_chk_css)
        lay.addWidget(self._wa_hangup_chk)
        self._populate_wa_devices(refresh=False)

        row = QHBoxLayout(); row.setSpacing(8)
        ok = QPushButton("▸  APPLY && SAVE PROFILE")
        ok.setFixedHeight(32)
        ok.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        ok.setCursor(Qt.CursorShape.PointingHandCursor)
        ok.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px; }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}
        """)
        ok.clicked.connect(self._apply)
        row.addWidget(ok, 2)

        cancel = QPushButton("CLOSE")
        cancel.setFixedHeight(32)
        cancel.setFont(QFont("Courier New", 9))
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px; }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        cancel.clicked.connect(self.hide)
        row.addWidget(cancel, 1)
        lay.addLayout(row)

    def _populate_devices(self, refresh: bool = False):
        from core.audio_devices import list_devices
        from memory.config_manager import get_input_device, get_output_device

        cur_in = self._in_box.currentData() if self._in_box.count() else get_input_device()
        cur_out = self._out_box.currentData() if self._out_box.count() else get_output_device()

        def _fill(box: QComboBox, kind: str, current: str):
            box.blockSignals(True)
            box.clear()
            box.addItem(self._DEFAULT_LABEL, "")
            for name in list_devices(kind, refresh=refresh):
                box.addItem(name, name)
            idx = box.findData(current) if current else 0
            box.setCurrentIndex(idx if idx >= 0 else 0)
            if current and idx < 0:
                box.addItem(f"{current}  (not connected)", current)
                box.setCurrentIndex(box.count() - 1)
            box.blockSignals(False)

        _fill(self._in_box, "input", cur_in or "")
        _fill(self._out_box, "output", cur_out or "")
        if hasattr(self, "_wa_out_box") and hasattr(self, "_wa_in_box"):
            self._populate_wa_devices(refresh=refresh)

    def _populate_wa_devices(self, refresh: bool = False):
        from core.audio_devices import list_devices
        from memory.config_manager import get_whatsapp_call_config

        cfg = get_whatsapp_call_config()
        cur_wout = self._wa_out_box.currentData() if self._wa_out_box.count() else cfg.get("output_device", "")
        cur_win = self._wa_in_box.currentData() if self._wa_in_box.count() else cfg.get("input_device", "")

        def _fill_wa(box: QComboBox, kind: str, current: str):
            box.blockSignals(True)
            box.clear()
            box.addItem(f"{self._DEFAULT_LABEL} (Speakers/Mic)", "")
            for name in list_devices(kind, refresh=refresh):
                box.addItem(name, name)
            idx = box.findData(current) if current else 0
            box.setCurrentIndex(idx if idx >= 0 else 0)
            if current and idx < 0:
                box.addItem(f"{current}  (not connected)", current)
                box.setCurrentIndex(box.count() - 1)
            box.blockSignals(False)

        _fill_wa(self._wa_out_box, "output", cur_wout or "")
        _fill_wa(self._wa_in_box, "input", cur_win or "")
        self._wa_hangup_chk.setChecked(bool(cfg.get("auto_hangup", True)))

    def _current_profile(self) -> dict:
        return {
            "gain": round(self._boost_slider.value() / 10.0, 2),
            "noise_gate": round(self._gate_slider.value() / 1000.0, 4),
            "agc_enabled": self._agc_chk.isChecked(),
            "agc_target": 0.17,
            "hpf_enabled": self._hpf_chk.isChecked(),
            "limiter_enabled": self._lim_chk.isChecked(),
        }

    def _load_profile_into_ui(self, prof: dict):
        for w in (self._boost_slider, self._gate_slider, self._agc_chk, self._hpf_chk, self._lim_chk):
            w.blockSignals(True)
        self._boost_slider.setValue(int(round(float(prof.get("gain", 1.0)) * 10)))
        self._gate_slider.setValue(int(round(float(prof.get("noise_gate", 0.0)) * 1000)))
        self._agc_chk.setChecked(bool(prof.get("agc_enabled", False)))
        self._hpf_chk.setChecked(bool(prof.get("hpf_enabled", True)))
        self._lim_chk.setChecked(bool(prof.get("limiter_enabled", True)))
        for w in (self._boost_slider, self._gate_slider, self._agc_chk, self._hpf_chk, self._lim_chk):
            w.blockSignals(False)
        self._on_dsp_ui_changed()

    def _on_input_device_switched(self):
        from memory.config_manager import get_mic_profile
        dev_name = self._in_box.currentData() or ""
        prof = get_mic_profile(dev_name)
        self._load_profile_into_ui(prof)
        self._status_lbl.setText(f"Loaded saved profile for '{dev_name or self._DEFAULT_LABEL}' ({prof['gain']:.1f}x).")
        if self._test_stream is not None:
            self._stop_test_stream()
            self._start_test_stream()

    def _apply_preset(self, key: str):
        preset = self._MIC_PRESETS.get(key)
        if not preset:
            return
        self._load_profile_into_ui(preset)
        self._status_lbl.setText(f"Preset applied: {preset['label']}")

    def _on_dsp_ui_changed(self):
        prof = self._current_profile()
        db = self._linear_to_db(prof["gain"])
        self._boost_val_lbl.setText(f"{prof['gain']:.1f}x ({db:+.1f} dB)")
        g_pct = prof["noise_gate"] * 100.0
        self._gate_val_lbl.setText("Off (0.0%)" if prof["noise_gate"] <= 0.0 else f"{g_pct:.1f}%")
        self._test_proc.update_settings(**prof)
        self._meter.set_levels(-60.0, -60.0, prof["noise_gate"])
        self.dsp_changed.emit(prof)

    def _start_test_stream(self) -> bool:
        if self._test_stream is not None:
            return True
        try:
            import sounddevice as sd
            from core.audio_devices import resolve
            dev_name = self._in_box.currentData() or ""
            dev_idx = resolve(dev_name, "input")
            self.test_pause_changed.emit(True)
            self._test_proc.reset_state()

            def _cb(indata, frames, time_info, status):
                pcm = indata.copy()
                proc = self._test_proc.process(pcm, 16000)
                if self._calib_mode == "noise":
                    self._calib_noise_blocks.append(pcm)
                elif self._calib_mode == "speech":
                    self._calib_speech_blocks.append(pcm)
                elif self._calib_mode == "loopback":
                    self._loopback_blocks.append(proc)

            self._test_stream = sd.InputStream(
                samplerate=16000, channels=1, dtype="int16",
                blocksize=1024, device=dev_idx, callback=_cb,
            )
            self._test_stream.start()
            self._meter_timer.start()
            self._test_btn.setText("⏹  STOP TEST")
            return True
        except Exception as e:
            self.test_pause_changed.emit(False)
            self._status_lbl.setText(f"Could not open test mic: {e}")
            self._test_stream = None
            return False

    def _stop_test_stream(self):
        self._meter_timer.stop()
        self._calib_mode = None
        if self._test_stream is not None:
            try:
                self._test_stream.stop()
                self._test_stream.close()
            except Exception:
                pass
            self._test_stream = None
        self.test_pause_changed.emit(False)
        self._test_btn.setText("🎙  LIVE TEST")

    def _toggle_live_test(self):
        if self._test_stream is not None:
            self._stop_test_stream()
            self._status_lbl.setText("Live mic test stopped.")
        else:
            if self._start_test_stream():
                self._status_lbl.setText("Live monitoring active — speak now to check Raw vs Boosted levels.")

    def _start_auto_calibrate(self):
        self._calib_noise_blocks = []
        self._calib_speech_blocks = []
        if not self._start_test_stream():
            return
        self._calib_mode = "noise"
        self._calib_started = time.monotonic()
        self._status_lbl.setText("Step 1/2 (1.5s): Stay silent — measuring room background noise...")

    def _start_loopback_test(self):
        self._loopback_blocks = []
        if not self._start_test_stream():
            return
        self._calib_mode = "loopback"
        self._calib_started = time.monotonic()
        self._status_lbl.setText("Recording 3.0s sample through Mic Boost & DSP — speak normally...")

    def _on_meter_tick(self):
        t = self._test_proc.telemetry()
        prof = self._current_profile()
        self._meter.set_levels(
            t["raw_db"], t["out_db"], prof["noise_gate"], t["clipped"], t["gate_open"]
        )
        gate_state = "OPEN" if t["gate_open"] else "GATED"
        clip_txt = " CLIP!" if t["clipped"] else ""
        self._telem_lbl.setText(
            f"Raw: {t['raw_db']:5.1f} dB -> Out: {t['out_db']:5.1f} dB  |  Eff Gain: {t['eff_gain']:.1f}x  |  Gate: {gate_state}{clip_txt}"
        )
        if self._calib_mode == "noise":
            el = time.monotonic() - self._calib_started
            if el >= 1.5:
                self._calib_mode = "speech"
                self._calib_started = time.monotonic()
                self._status_lbl.setText("Step 2/2 (2.5s): Speak normally now (e.g. 'Hey Shavis, testing my mic')...")
        elif self._calib_mode == "speech":
            el = time.monotonic() - self._calib_started
            if el >= 2.5:
                self._calib_mode = None
                res = self._analyze_calibration(self._calib_noise_blocks, self._calib_speech_blocks, 16000)
                self._load_profile_into_ui(res)
                self._status_lbl.setText(
                    f"✓ {res['diagnosis']} Noise {res['noise_db']:.1f} dB -> Gate {res['noise_gate']*100:.1f}%"
                )
        elif self._calib_mode == "loopback":
            el = time.monotonic() - self._calib_started
            if el >= 3.0:
                import numpy as np
                blocks = list(self._loopback_blocks)
                self._stop_test_stream()
                if blocks:
                    audio = np.concatenate(blocks, axis=0)
                    self._status_lbl.setText("Playing back 3s calibrated recording on selected speakers...")
                    self._play_loopback_async(audio)

    def _play_loopback_async(self, pcm_int16):
        out_name = self._out_box.currentData() or ""
        def _run():
            try:
                import sounddevice as sd
                import numpy as np
                from core.audio_devices import resolve
                idx = resolve(out_name, "output")
                f32 = pcm_int16.astype(np.float32) / 32768.0
                sd.play(f32, samplerate=16000, device=idx)
                sd.wait()
            except Exception as e:
                print(f"[MicStudio] Playback error: {e}")
        threading.Thread(target=_run, daemon=True).start()

    def hideEvent(self, ev):
        self._stop_test_stream()
        super().hideEvent(ev)

    def closeEvent(self, ev):
        self._stop_test_stream()
        super().closeEvent(ev)

    def _apply(self):
        from memory.config_manager import (
            get_input_device, get_output_device,
            save_input_device, save_output_device, save_mic_profile,
            save_whatsapp_call_config,
        )
        self._stop_test_stream()
        new_in  = self._in_box.currentData()  or ""
        new_out = self._out_box.currentData() or ""
        prof    = self._current_profile()
        changed = (new_in != get_input_device()) or (new_out != get_output_device())
        save_input_device(new_in)
        save_output_device(new_out)
        save_mic_profile(prof, new_in)
        if hasattr(self, "_wa_out_box"):
            save_whatsapp_call_config(
                output_device=self._wa_out_box.currentData() or "",
                input_device=self._wa_in_box.currentData() or "",
                auto_hangup=self._wa_hangup_chk.isChecked(),
            )
        self.dsp_changed.emit(prof)
        self.hide()
        if changed:
            self.picked.emit()


class WakeConfigOverlay(_HudOverlay):
    """Wake Word Settings, Sensitivity Tuning & Live Phrase Tester."""

    config_saved = pyqtSignal(dict)
    test_pause_changed = pyqtSignal(bool)
    _OW = 610

    def __init__(self, telemetry_cb=None, parent=None):
        super().__init__(parent)
        self._telemetry_cb = telemetry_cb
        self._test_det = None
        self._test_stream = None
        self._test_timer = QTimer(self)
        self._test_timer.setInterval(90)
        self._test_timer.timeout.connect(self._on_tick)

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            WakeConfigOverlay {{
                background: rgba(2, 10, 18, 248);
                border: 1px solid {C.PRI};
                border-radius: 10px;
            }}
        """)
        self.setFixedWidth(self._OW)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(8)

        hdr = QLabel("🎙  WAKE WORD CONFIGURATION & LIVE TEST")
        hdr.setFont(QFont("Courier New", 11, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        lay.addWidget(hdr)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER};")
        lay.addWidget(sep)

        _combo_css = (
            f"QComboBox {{ background: #030d14; color: {C.TEXT}; border: 1px solid {C.BORDER_B}; "
            f"border-radius: 4px; padding: 4px 8px; }}"
            f"QComboBox QAbstractItemView {{ background: #030d14; color: {C.TEXT}; selection-background-color: {C.PRI_GHO}; }}"
        )
        _btn_small = (
            f"QPushButton {{ background: transparent; color: {C.PRI}; border: 1px solid {C.BORDER_B}; "
            f"border-radius: 4px; padding: 0 10px; font-family: 'Courier New'; font-size: 9pt; }}"
            f"QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}"
        )
        _slider_css = (
            f"QSlider::groove:horizontal {{ height: 6px; background: #051824; border: 1px solid {C.BORDER}; border-radius: 3px; }}"
            f"QSlider::sub-page:horizontal {{ background: {C.PRI}; border-radius: 3px; }}"
            f"QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; "
            f"background: {C.WHITE}; border: 2px solid {C.PRI}; }}"
        )
        _chk_css = (
            f"QCheckBox {{ color: {C.TEXT}; background: transparent; font-family: 'Courier New'; font-size: 8.5pt; spacing: 6px; }}"
            f"QCheckBox::indicator {{ width: 13px; height: 13px; border: 1px solid {C.BORDER_B}; border-radius: 2px; background: #030d14; }}"
            f"QCheckBox::indicator:checked {{ background: {C.PRI}; border-color: {C.PRI}; }}"
        )

        from core.wake_word import list_available_wake_models, resolve_wake_model
        from memory.config_manager import get_wake_config, get_never_sleep_enabled
        cfg = get_wake_config()

        lbl_m = QLabel("ACTIVE WAKE MODEL")
        lbl_m.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        lbl_m.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        lay.addWidget(lbl_m)

        m_row = QHBoxLayout(); m_row.setSpacing(6)
        self._model_box = QComboBox()
        self._model_box.setFont(QFont("Courier New", 9))
        self._model_box.setFixedHeight(28)
        self._model_box.setStyleSheet(_combo_css)
        for item in list_available_wake_models():
            self._model_box.addItem(item["label"], item["id"])
        idx = self._model_box.findData(cfg["model"])
        if idx >= 0:
            self._model_box.setCurrentIndex(idx)
        m_row.addWidget(self._model_box, 1)

        browse_btn = QPushButton("📂 .ONNX")
        browse_btn.setFixedHeight(28)
        browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        browse_btn.setStyleSheet(_btn_small)
        browse_btn.clicked.connect(self._browse_onnx)
        m_row.addWidget(browse_btn)
        lay.addLayout(m_row)

        self._custom_path = cfg.get("custom_model_path", "")
        _, cur_phrase, cur_label = resolve_wake_model(cfg["model"], self._custom_path)
        self._model_note = QLabel(
            f"Active phrase: '{cur_phrase}' ({cur_label}). "
            f"Frontline: hey_shavis_v8.onnx | FB1: hey_shavis_v3.onnx | FB2: hey_shavis_v2.onnx. "
            f"Try Balanced/Sensitive (0.25–0.35) + AGC for quiet mics."
        )
        self._model_note.setWordWrap(True)
        self._model_note.setFont(QFont("Courier New", 8))
        self._model_note.setStyleSheet(f"color: {C.TEXT_MED}; background: rgba(0,20,34,120); border: 1px solid {C.BORDER}; border-radius: 4px; padding: 6px;")
        lay.addWidget(self._model_note)

        t_hdr = QHBoxLayout()
        t_lbl = QLabel("DETECTION THRESHOLD (LOWER = MORE SENSITIVE)")
        t_lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        t_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        self._thr_val_lbl = QLabel(f"{cfg['threshold']:.2f}")
        self._thr_val_lbl.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        self._thr_val_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        t_hdr.addWidget(t_lbl); t_hdr.addStretch(); t_hdr.addWidget(self._thr_val_lbl)
        lay.addLayout(t_hdr)

        self._thr_slider = QSlider(Qt.Orientation.Horizontal)
        self._thr_slider.setRange(15, 80)
        self._thr_slider.setValue(int(round(cfg["threshold"] * 100)))
        self._thr_slider.setStyleSheet(_slider_css)
        self._thr_slider.valueChanged.connect(self._on_ui_changed)
        lay.addWidget(self._thr_slider)

        p_row = QHBoxLayout(); p_row.setSpacing(6)
        for name, val in (("Sensitive (0.25)", 25), ("Balanced (0.35)", 35), ("Strict (0.55)", 55)):
            pb = QPushButton(name)
            pb.setFixedHeight(24)
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.setStyleSheet(_btn_small)
            pb.clicked.connect(lambda _=False, v=val: self._thr_slider.setValue(v))
            p_row.addWidget(pb, 1)
        lay.addLayout(p_row)

        opt_row = QHBoxLayout(); opt_row.setSpacing(10)
        self._agc_chk = QCheckBox("Wake Auto-Gain (AGC for quiet mics)")
        self._agc_chk.setChecked(bool(cfg.get("wake_agc", True)))
        self._agc_chk.setStyleSheet(_chk_css)
        self._agc_chk.toggled.connect(self._on_ui_changed)
        opt_row.addWidget(self._agc_chk, 1)

        cd_lbl = QLabel("Cooldown:")
        cd_lbl.setFont(QFont("Courier New", 8))
        cd_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        opt_row.addWidget(cd_lbl)
        self._cd_box = QComboBox()
        self._cd_box.setFont(QFont("Courier New", 8))
        self._cd_box.setFixedHeight(24)
        self._cd_box.setStyleSheet(_combo_css)
        for secs in (1.0, 2.0, 3.5, 5.0):
            self._cd_box.addItem(f"{secs:.1f}s", secs)
        cidx = self._cd_box.findData(round(float(cfg.get("cooldown_sec", 2.0)), 1))
        if cidx >= 0:
            self._cd_box.setCurrentIndex(cidx)
        opt_row.addWidget(self._cd_box)
        lay.addLayout(opt_row)

        self._never_sleep_chk = QCheckBox("Never Sleep (Stay awake continuously — disable auto-sleep)")
        self._never_sleep_chk.setChecked(bool(cfg.get("never_sleep") or get_never_sleep_enabled()))
        self._never_sleep_chk.setStyleSheet(_chk_css)
        lay.addWidget(self._never_sleep_chk)

        # Live Confidence Bar + Test Controls
        self._score_bar = QProgressBar()
        self._score_bar.setRange(0, 100)
        self._score_bar.setValue(0)
        self._score_bar.setFixedHeight(16)
        self._score_bar.setFormat("Wake Confidence: %p%")
        self._score_bar.setStyleSheet(f"""
            QProgressBar {{
                background: #020b12; color: {C.WHITE};
                border: 1px solid {C.BORDER_B}; border-radius: 4px;
                text-align: center; font-family: 'Courier New'; font-size: 8pt;
            }}
            QProgressBar::chunk {{ background: {C.PRI}; border-radius: 3px; }}
        """)
        lay.addWidget(self._score_bar)

        self._live_lbl = QLabel("Press 'LIVE TEST' and say your wake phrase to see real-time score.")
        self._live_lbl.setFont(QFont("Courier New", 8))
        self._live_lbl.setWordWrap(True)
        self._live_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        lay.addWidget(self._live_lbl)

        t_row = QHBoxLayout(); t_row.setSpacing(6)
        self._test_btn = QPushButton("🎙  LIVE WAKE TEST")
        self._test_btn.setFixedHeight(28)
        self._test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._test_btn.setStyleSheet(_btn_small)
        self._test_btn.clicked.connect(self._toggle_test)
        t_row.addWidget(self._test_btn, 1)

        reset_pk = QPushButton("↺ RESET PEAK")
        reset_pk.setFixedHeight(28)
        reset_pk.setCursor(Qt.CursorShape.PointingHandCursor)
        reset_pk.setStyleSheet(_btn_small)
        reset_pk.clicked.connect(self._reset_peak)
        t_row.addWidget(reset_pk)
        lay.addLayout(t_row)

        b_row = QHBoxLayout(); b_row.setSpacing(8)
        save_btn = QPushButton("▸  SAVE && APPLY")
        save_btn.setFixedHeight(32)
        save_btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px; }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}
        """)
        save_btn.clicked.connect(self._apply)
        b_row.addWidget(save_btn, 2)

        close_btn = QPushButton("CLOSE")
        close_btn.setFixedHeight(32)
        close_btn.setFont(QFont("Courier New", 9))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px; }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        close_btn.clicked.connect(self.hide)
        b_row.addWidget(close_btn, 1)
        lay.addLayout(b_row)

        self._model_box.currentIndexChanged.connect(self._on_model_changed)

    def _browse_onnx(self):
        from PyQt6.QtWidgets import QFileDialog
        p, _ = QFileDialog.getOpenFileName(
            self, "Select OpenWakeWord ONNX Model", "", "ONNX Wake Models (*.onnx)"
        )
        if not p:
            return
        self._custom_path = p
        idx = self._model_box.findData("custom")
        if idx >= 0:
            self._model_box.setCurrentIndex(idx)
        self._on_model_changed()

    def _on_model_changed(self):
        from core.wake_word import resolve_wake_model
        mc = self._model_box.currentData() or "auto"
        _, ph, lbl = resolve_wake_model(mc, self._custom_path)
        self._model_note.setText(
            f"Selected: '{ph}' ({lbl}). "
            f"Frontline: hey_shavis_v8.onnx | FB1: hey_shavis_v3.onnx | FB2: hey_shavis_v2.onnx. "
            f"Recommended threshold: 0.25–0.35 with Wake Auto-Gain ON."
        )
        if self._test_det is not None:
            self._stop_test()
            self._start_test()

    def _on_ui_changed(self):
        thr = self._thr_slider.value() / 100.0
        self._thr_val_lbl.setText(f"{thr:.2f}")
        if self._test_det is not None:
            self._test_det.update_config(
                threshold=thr,
                wake_agc=self._agc_chk.isChecked(),
            )

    def _reset_peak(self):
        if self._test_det is not None:
            self._test_det.reset_peak()
        self._score_bar.setValue(0)
        self._live_lbl.setText("Peak reset — say your wake phrase.")

    def _toggle_test(self):
        if self._test_stream is not None:
            self._stop_test()
            self._live_lbl.setText("Live wake test stopped.")
        else:
            self._start_test()

    def _start_test(self):
        try:
            import sounddevice as sd
            from core.audio_devices import resolve
            from core.wake_word import WakeWordDetector
            from memory.config_manager import get_input_device

            thr = self._thr_slider.value() / 100.0
            mc = self._model_box.currentData() or "auto"
            cd = float(self._cd_box.currentData() or 2.0)

            self.test_pause_changed.emit(True)
            self._test_det = WakeWordDetector(
                on_detect=lambda _s=0.0: None,
                threshold=thr,
                model_choice=mc,
                custom_model_path=self._custom_path,
                wake_agc=self._agc_chk.isChecked(),
                cooldown_sec=cd,
            )
            if not self._test_det.start():
                err = self._test_det.status().get("last_error") or "Model load failed"
                self._stop_test()
                self._live_lbl.setText(f"Could not start detector: {err}")
                return

            in_idx = resolve(get_input_device(), "input")
            def _cb(indata, frames, ti, st):
                if self._test_det is not None:
                    self._test_det.feed(indata)

            self._test_stream = sd.InputStream(
                samplerate=16000, channels=1, dtype="int16",
                blocksize=1024, device=in_idx, callback=_cb,
            )
            self._test_stream.start()
            self._test_timer.start()
            self._test_btn.setText("⏹  STOP TEST")
            self._live_lbl.setText("Listening locally — say your wake phrase clearly now...")
        except Exception as e:
            self._stop_test()
            self._live_lbl.setText(f"Mic test failed: {e}")

    def _stop_test(self):
        self._test_timer.stop()
        if self._test_stream is not None:
            try:
                self._test_stream.stop()
                self._test_stream.close()
            except Exception:
                pass
            self._test_stream = None
        if self._test_det is not None:
            try:
                self._test_det.stop()
            except Exception:
                pass
            self._test_det = None
        self.test_pause_changed.emit(False)
        self._test_btn.setText("🎙  LIVE WAKE TEST")

    def _on_tick(self):
        if self._test_det is None:
            return
        st = self._test_det.status()
        last = float(st.get("last_score", 0.0))
        peak = float(st.get("peak_score", 0.0))
        thr = float(st.get("threshold", 0.35))
        det_n = int(st.get("detections", 0))
        pct = min(100, int(round(last * 100)))
        self._score_bar.setValue(pct)
        hit = peak >= thr
        color = C.GREEN if last >= thr else (C.ACC if last >= thr * 0.6 else C.PRI)
        self._score_bar.setStyleSheet(f"""
            QProgressBar {{
                background: #020b12; color: {C.WHITE};
                border: 1px solid {C.GREEN if hit else C.BORDER_B}; border-radius: 4px;
                text-align: center; font-family: 'Courier New'; font-size: 8pt;
            }}
            QProgressBar::chunk {{ background: {color}; border-radius: 3px; }}
        """)
        self._live_lbl.setText(
            f"Phrase: {st.get('active_phrase')}  |  Live: {last:.2f}  |  Peak: {peak:.2f} "
            f"(Thr {thr:.2f})  |  Triggered: {det_n}x"
        )

    def hideEvent(self, ev):
        self._stop_test()
        super().hideEvent(ev)

    def closeEvent(self, ev):
        self._stop_test()
        super().closeEvent(ev)

    def _apply(self):
        from memory.config_manager import save_wake_config
        self._stop_test()
        saved = save_wake_config(
            threshold=round(self._thr_slider.value() / 100.0, 2),
            model=self._model_box.currentData() or "auto",
            custom_model_path=self._custom_path,
            wake_agc=self._agc_chk.isChecked(),
            cooldown_sec=float(self._cd_box.currentData() or 2.0),
            never_sleep=self._never_sleep_chk.isChecked(),
        )
        self.config_saved.emit(saved)
        self.hide()


class DesktopPilotOverlay(_HudOverlay):
    """SI Desktop Pilot, Visual Guide & Safety Control Panel."""

    _OW = 560

    def __init__(self, parent=None, on_log=None):
        super().__init__(parent)
        self._on_log = on_log
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            DesktopPilotOverlay {{
                background: rgba(0, 6, 10, 246);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
            QLabel {{ color: {C.TEXT}; background: transparent; }}
            QCheckBox {{ color: {C.TEXT}; font-family: 'Segoe UI'; font-size: 9pt; spacing: 6px; }}
            QLineEdit, QTextEdit {{
                background: #020b12; color: {C.WHITE};
                border: 1px solid {C.BORDER}; border-radius: 4px;
                padding: 5px 8px; font-family: 'Consolas'; font-size: 9pt;
            }}
        """)
        self.setFixedWidth(self._OW)

        from memory.config_manager import get_pilot_config
        cfg = get_pilot_config()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(10)

        hdr = QLabel("◈  SI DESKTOP PILOT & VISUAL GUIDE")
        hdr.setFont(QFont("Courier New", 11, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.PRI};")
        lay.addWidget(hdr)

        sub = QLabel(
            "Configure how SHAVIS sees, points on screen (Guide Mode), acts in background apps, "
            "or automates desktop workflows with Esc x2 emergency stop."
        )
        sub.setWordWrap(True)
        sub.setFont(QFont("Segoe UI", 8))
        sub.setStyleSheet(f"color: {C.TEXT_MED};")
        lay.addWidget(sub)

        # Mode & Mouse Speed row
        sel_row = QHBoxLayout(); sel_row.setSpacing(12)
        m_box_w = QVBoxLayout(); m_box_w.setSpacing(3)
        m_lbl = QLabel("OPERATION MODE")
        m_lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        m_lbl.setStyleSheet(f"color: {C.PRI_DIM};")
        m_box_w.addWidget(m_lbl)
        self._mode_box = QComboBox()
        self._mode_box.setStyleSheet(
            f"QComboBox {{ background: #020b12; color: {C.WHITE}; border: 1px solid {C.BORDER_B}; padding: 4px 8px; }}"
        )
        self._mode_box.addItem("Drive (Interactive Mouse & Keyboard)", "drive")
        self._mode_box.addItem("Guide Only (Point & Highlight — Never Clicks)", "guide")
        self._mode_box.addItem("Background (UIA App Controls — No Cursor Move)", "background")
        idx = self._mode_box.findData(cfg.get("mode", "drive"))
        if idx >= 0:
            self._mode_box.setCurrentIndex(idx)
        m_box_w.addWidget(self._mode_box)
        sel_row.addLayout(m_box_w, 2)

        sp_box_w = QVBoxLayout(); sp_box_w.setSpacing(3)
        sp_lbl = QLabel("MOUSE SPEED")
        sp_lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        sp_lbl.setStyleSheet(f"color: {C.PRI_DIM};")
        sp_box_w.addWidget(sp_lbl)
        self._speed_box = QComboBox()
        self._speed_box.setStyleSheet(
            f"QComboBox {{ background: #020b12; color: {C.WHITE}; border: 1px solid {C.BORDER_B}; padding: 4px 8px; }}"
        )
        self._speed_box.addItem("Slow (Easy to follow/steer)", "slow")
        self._speed_box.addItem("Normal (Balanced)", "normal")
        self._speed_box.addItem("Fast (Max speed)", "fast")
        sidx = self._speed_box.findData(cfg.get("mouse_speed", "normal"))
        if sidx >= 0:
            self._speed_box.setCurrentIndex(sidx)
        sp_box_w.addWidget(self._speed_box)
        sel_row.addLayout(sp_box_w, 1)
        lay.addLayout(sel_row)

        # Safeguards & Feature Toggles
        t_lbl = QLabel("CONTROLS & SAFETY SAFEGUARDS")
        t_lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        t_lbl.setStyleSheet(f"color: {C.PRI_DIM};")
        lay.addWidget(t_lbl)

        self._chk_overlay = QCheckBox("On-screen visual guide overlays (circle, arrow, box, #ID badges)")
        self._chk_overlay.setChecked(cfg.get("overlay_enabled", True))
        lay.addWidget(self._chk_overlay)

        self._chk_yield = QCheckBox("Pause immediately when you move the mouse or click (User Takeover)")
        self._chk_yield.setChecked(cfg.get("pause_on_user_input", True))
        lay.addWidget(self._chk_yield)

        self._chk_esc = QCheckBox("Emergency Stop Kill-Switch (Press Esc twice within 1s)")
        self._chk_esc.setChecked(cfg.get("double_esc_stop", True))
        lay.addWidget(self._chk_esc)

        self._chk_confirm = QCheckBox("Ask before high-stakes actions (Send, Delete, Pay, Submit)")
        self._chk_confirm.setChecked(cfg.get("safety_confirmations", True))
        lay.addWidget(self._chk_confirm)

        self._chk_pwd = QCheckBox("Password Field Shield (Block reading or typing into password fields)")
        self._chk_pwd.setChecked(cfg.get("password_shield", True))
        lay.addWidget(self._chk_pwd)

        self._chk_verify = QCheckBox("Verify screen state after every step during multi-step tasks")
        self._chk_verify.setChecked(cfg.get("verify_steps", True))
        lay.addWidget(self._chk_verify)

        # Privacy-Shielded Apps
        p_lbl = QLabel("PRIVACY-SHIELDED APPS (Comma-separated — blocked from vision/UIA):")
        p_lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        p_lbl.setStyleSheet(f"color: {C.PRI_DIM};")
        lay.addWidget(p_lbl)
        self._priv_edit = QLineEdit(", ".join(cfg.get("private_apps") or []))
        self._priv_edit.setPlaceholderText("e.g. 1password, bitwarden, chase, incognito")
        lay.addWidget(self._priv_edit)

        # Custom Instructions
        i_lbl = QLabel("CUSTOM PILOT INSTRUCTIONS (Rules followed during desktop tasks):")
        i_lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        i_lbl.setStyleSheet(f"color: {C.PRI_DIM};")
        lay.addWidget(i_lbl)
        self._instr_edit = QTextEdit()
        self._instr_edit.setFixedHeight(62)
        self._instr_edit.setPlainText(cfg.get("custom_instructions") or "")
        self._instr_edit.setPlaceholderText("e.g. Always open links in Chrome; never modify system files without asking...")
        lay.addWidget(self._instr_edit)

        # Quick Test Tools Row
        u_row = QHBoxLayout(); u_row.setSpacing(8)
        insp_btn = QPushButton("⌖  INSPECT FRONT WINDOW (#IDs)")
        insp_btn.setFixedHeight(28)
        insp_btn.setFont(QFont("Courier New", 8))
        insp_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        insp_btn.setStyleSheet(f"QPushButton {{ background: #041520; color: {C.PRI}; border: 1px solid {C.BORDER_B}; border-radius: 3px; }} QPushButton:hover {{ border-color: {C.PRI}; }}")
        insp_btn.clicked.connect(self._quick_inspect)
        u_row.addWidget(insp_btn, 1)

        clr_btn = QPushButton("✕  CLEAR OVERLAYS")
        clr_btn.setFixedHeight(28)
        clr_btn.setFont(QFont("Courier New", 8))
        clr_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clr_btn.setStyleSheet(f"QPushButton {{ background: #041520; color: {C.TEXT_MED}; border: 1px solid {C.BORDER}; border-radius: 3px; }} QPushButton:hover {{ color: {C.WHITE}; border-color: {C.BORDER_B}; }}")
        clr_btn.clicked.connect(self._clear_overlays)
        u_row.addWidget(clr_btn, 1)
        lay.addLayout(u_row)

        self._status_lbl = QLabel("")
        self._status_lbl.setFont(QFont("Consolas", 8))
        self._status_lbl.setStyleSheet(f"color: {C.GREEN};")
        lay.addWidget(self._status_lbl)

        # Save / Close
        b_row = QHBoxLayout(); b_row.setSpacing(8)
        save_btn = QPushButton("▸  SAVE && APPLY")
        save_btn.setFixedHeight(32)
        save_btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setStyleSheet(f"QPushButton {{ background: transparent; color: {C.PRI}; border: 1px solid {C.PRI_DIM}; border-radius: 3px; }} QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}")
        save_btn.clicked.connect(self._apply)
        b_row.addWidget(save_btn, 2)

        close_btn = QPushButton("CLOSE")
        close_btn.setFixedHeight(32)
        close_btn.setFont(QFont("Courier New", 9))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"QPushButton {{ background: transparent; color: {C.TEXT_MED}; border: 1px solid {C.BORDER}; border-radius: 3px; }} QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}")
        close_btn.clicked.connect(self.hide)
        b_row.addWidget(close_btn, 1)
        lay.addLayout(b_row)

    def _quick_inspect(self):
        try:
            self.hide()
            QTimer.singleShot(250, self._run_inspect)
        except Exception as e:
            self._status_lbl.setText(f"Inspect failed: {e}")

    def _run_inspect(self):
        try:
            from actions.desktop_pilot import desktop_pilot
            res = desktop_pilot({"action": "inspect_screen", "show_marks": True, "seconds": 6.0})
            first_line = res.splitlines()[0] if res else "Inspected."
            if callable(self._on_log):
                self._on_log(f"SYS: Desktop Pilot inspected -> {first_line}")
        except Exception as e:
            if callable(self._on_log):
                self._on_log(f"SYS: Desktop Pilot inspect error: {e}")

    def _clear_overlays(self):
        try:
            from core import hud_overlay
            hud_overlay.clear()
            self._status_lbl.setText("Cleared all desktop overlays.")
        except Exception as e:
            self._status_lbl.setText(f"Clear error: {e}")

    def _apply(self):
        from memory.config_manager import save_pilot_config
        saved = save_pilot_config(
            mode=self._mode_box.currentData() or "drive",
            mouse_speed=self._speed_box.currentData() or "normal",
            overlay_enabled=self._chk_overlay.isChecked(),
            pause_on_user_input=self._chk_yield.isChecked(),
            double_esc_stop=self._chk_esc.isChecked(),
            safety_confirmations=self._chk_confirm.isChecked(),
            password_shield=self._chk_pwd.isChecked(),
            verify_steps=self._chk_verify.isChecked(),
            private_apps=self._priv_edit.text(),
            custom_instructions=self._instr_edit.toPlainText(),
        )
        if callable(self._on_log):
            self._on_log(
                f"SYS: Desktop Pilot config updated (mode={saved['mode']}, speed={saved['mouse_speed']}, "
                f"overlay={saved['overlay_enabled']}, esc_x2={saved['double_esc_stop']})."
            )
        self.hide()


class MemoryOverlay(_HudOverlay):
    """Everything SHAVIS has stored about you, and when it learned it.

    Memory used to be a 2200-character store that deleted its oldest entries
    when full and mentioned it only on stdout. The cap is gone; this panel is
    the other half of that change — a memory you cannot inspect is a memory you
    cannot trust, and 'delete' has to be something the person can do."""

    _OW = 520

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            MemoryOverlay {{
                background: rgba(0, 6, 10, 246);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._OW)

        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(20, 16, 20, 16)
        self._lay.setSpacing(5)
        self._rebuild()

    def _clear_layout(self):
        """Take every item out of the layout and detach it from the widget tree
        in this call.

        deleteLater() on its own is not enough: it queues destruction for the
        next event-loop pass, and until then the old rows are still children of
        this widget and still paint — which is what drew half of the previous
        panel over the new one. setParent(None) removes them from the tree now;
        deleteLater() then frees them safely."""
        while self._lay.count():
            item = self._lay.takeAt(0)
            w = item.widget()
            if w is not None:
                # hide() stops it painting in this frame; deleteLater() frees it
                # safely afterwards. setParent(None) would also stop the paint,
                # but it turns the widget into a top-level window for the moment
                # between the two calls, which is not something to leave lying
                # around inside a click handler.
                w.hide()
                w.deleteLater()
                continue
            sub = item.layout()
            if sub is not None:
                while sub.count():
                    si = sub.takeAt(0)
                    sw = si.widget()
                    if sw is not None:
                        sw.hide()
                        sw.deleteLater()
                sub.deleteLater()

    def _settle(self, before):
        """Size the panel to its content, re-centre it, and repaint what the old
        size covered.

        The re-size has to happen here rather than at the end of _rebuild
        because Qt has not polished the freshly-created children at that point,
        so the size hint it would read is the empty-layout one. Measured: a
        first adjustSize() returned 32 px for a panel whose content needed 155,
        and a second call — after the same widgets had been through the event
        loop — returned 155. So this runs twice: once now, once on the next
        turn, from _rebuild.

        The re-centre and the repaint are needed because the overlay is placed
        by hand and is in no layout: shrinking it leaves it off-centre and
        leaves its former pixels on screen, since nothing tells the parent that
        region changed. The repaint has to cover the union of the old and new
        rectangles."""
        self._lay.invalidate()
        self._lay.activate()
        self.updateGeometry()
        self.adjustSize()

        p = self.parentWidget()
        if p is None:
            self.update()
            return
        self.move(max(0, (p.width()  - self.width())  // 2),
                  max(0, (p.height() - self.height()) // 2))
        p.update(before.united(self.geometry()))
        self.update()

    def _rebuild(self):
        before = self.geometry()
        self._clear_layout()

        from memory.memory_manager import all_entries_for_ui

        hdr = QLabel("🧠  WHAT SHAVIS REMEMBERS")
        hdr.setFont(QFont("Courier New", 12, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        self._lay.addWidget(hdr)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        self._lay.addWidget(sep)

        rows = all_entries_for_ui()

        mem_path = data_dir() / "memory" / "long_term.json"
        cap = QLabel(f"{len(rows)} stored facts — newest first.\n"
                     f"Standard persistent store: {mem_path}")
        cap.setWordWrap(True)
        cap.setFont(QFont("Courier New", 7))
        cap.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        self._lay.addWidget(cap)

        if not rows:
            empty = QLabel("Nothing stored yet.")
            empty.setFont(QFont("Courier New", 9))
            empty.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
            self._lay.addWidget(empty)
        else:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFixedHeight(min(420, 34 * len(rows) + 10))
            scroll.setStyleSheet(
                f"QScrollArea {{ border: 1px solid {C.BORDER}; border-radius: 3px; "
                f"background: transparent; }}"
            )
            inner = QWidget()
            ilay  = QVBoxLayout(inner)
            ilay.setContentsMargins(6, 6, 6, 6)
            ilay.setSpacing(3)

            for r in rows:
                line = QHBoxLayout(); line.setSpacing(6)
                txt = QLabel(f"<b>{r['key'].replace('_', ' ')}</b> "
                             f"<span style='color:{C.TEXT_MED}'>— {r['value']}</span>")
                txt.setWordWrap(True)
                txt.setFont(QFont("Courier New", 8))
                txt.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
                line.addWidget(txt, 1)

                meta = QLabel(f"{r['category'][:4]} · {r['updated'] or '—'}")
                meta.setFont(QFont("Courier New", 7))
                meta.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
                line.addWidget(meta)

                rm = QPushButton("✕")
                rm.setFixedSize(20, 20)
                rm.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
                rm.setCursor(Qt.CursorShape.PointingHandCursor)
                rm.setToolTip("Forget this")
                rm.setStyleSheet(f"""
                    QPushButton {{ background: transparent; color: {C.TEXT_DIM};
                        border: 1px solid {C.BORDER}; border-radius: 3px; }}
                    QPushButton:hover {{ color: {C.RED}; border-color: {C.RED}; }}
                """)
                rm.clicked.connect(
                    lambda _=False, c=r["category"], k=r["key"]: self._forget(c, k))
                line.addWidget(rm)

                holder = QWidget()
                holder.setLayout(line)
                ilay.addWidget(holder)

            ilay.addStretch()
            scroll.setWidget(inner)
            self._lay.addWidget(scroll)

        btn_row = QHBoxLayout(); btn_row.setSpacing(8)
        open_dir = QPushButton("📁  OPEN DATA FOLDER")
        open_dir.setFixedHeight(30)
        open_dir.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        open_dir.setCursor(Qt.CursorShape.PointingHandCursor)
        open_dir.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.PRI};
                border: 1px solid {C.BORDER_B}; border-radius: 3px; padding: 0 10px; }}
            QPushButton:hover {{ background: {C.PRI_GHO}; color: {C.WHITE}; }}
        """)
        open_dir.clicked.connect(self._open_data_folder)
        btn_row.addWidget(open_dir)

        close = QPushButton("CLOSE")
        close.setFixedHeight(30)
        close.setFont(QFont("Courier New", 9))
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px; }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        close.clicked.connect(self.hide)
        btn_row.addWidget(close, 1)
        self._lay.addLayout(btn_row)

        self._settle(before)
        # …and again once Qt has polished the new children, because the size
        # hint is not final until then. Harmless when the first pass already
        # got it right: _settle is idempotent.
        QTimer.singleShot(0, lambda g=before: self._settle(g))

    def _open_data_folder(self):
        try:
            from core.paths import ensure_data_dirs
            ensure_data_dirs()
            target = str(data_dir())
            if platform.system() == "Windows":
                os.startfile(target)
            elif platform.system() == "Darwin":
                subprocess.Popen(["open", target])
            else:
                subprocess.Popen(["xdg-open", target])
        except Exception as e:
            print(f"[MemoryOverlay] Could not open data folder: {e}")

    def _forget(self, category: str, key: str):
        from memory.memory_manager import forget
        forget(key, category)
        # Rebuild on the NEXT event-loop turn, not inside this click handler.
        # The rebuild destroys the very ✕ button that emitted this signal, and
        # Qt is entitled to touch the sender after a slot returns; tearing it
        # down mid-emission is how a widget ends up half-alive on screen.
        QTimer.singleShot(0, self._rebuild)


class ClipboardPanel(QWidget):
    """Floating panel shown when text is copied — offers quick Shavis actions."""

    action_requested = pyqtSignal(str)
    _W, _H = 326, 112

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            ClipboardPanel {{
                background: rgba(0, 8, 14, 248);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._W)
        self._clip_text = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 7)
        lay.setSpacing(4)

        hdr = QHBoxLayout(); hdr.setSpacing(4)
        icon_lbl = QLabel("◈  CLIPBOARD DETECTED")
        icon_lbl.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        icon_lbl.setStyleSheet(f"color: {C.ACC2}; background: transparent;")
        hdr.addWidget(icon_lbl); hdr.addStretch()
        x_btn = QPushButton("✕")
        x_btn.setFixedSize(16, 16)
        x_btn.setFont(QFont("Courier New", 8))
        x_btn.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; border: none;")
        x_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        x_btn.clicked.connect(self.hide)
        hdr.addWidget(x_btn)
        lay.addLayout(hdr)

        self._preview = QLabel()
        self._preview.setFont(QFont("Courier New", 8))
        self._preview.setStyleSheet(f"""
            color: {C.TEXT}; background: {C.PANEL2};
            border: 1px solid {C.BORDER}; border-radius: 3px; padding: 4px 6px;
        """)
        self._preview.setWordWrap(False)
        self._preview.setFixedHeight(28)
        lay.addWidget(self._preview)

        btn_row = QHBoxLayout(); btn_row.setSpacing(4)
        _bs = (f"QPushButton {{ background: {C.PANEL2}; color: {C.TEXT_MED}; "
               f"border: 1px solid {C.BORDER}; border-radius: 2px; }}"
               f"QPushButton:hover {{ color: {C.PRI}; border-color: {C.BORDER_B}; }}")
        for label, cmd_fmt in [
            ("TRANSLATE", "Translate this text to English: {text}"),
            ("SUMMARISE", "Summarise this: {text}"),
            ("EXPLAIN",   "Explain this: {text}"),
            ("FIX",       "Fix grammar and spelling: {text}"),
        ]:
            b = QPushButton(label)
            b.setFixedHeight(22)
            b.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(_bs)
            b.clicked.connect(lambda _, c=cmd_fmt: self._trigger(c))
            btn_row.addWidget(b)
        lay.addLayout(btn_row)

        self._dismiss_timer = QTimer(self)
        self._dismiss_timer.setSingleShot(True)
        self._dismiss_timer.timeout.connect(self.hide)
        self.hide()

    def _trigger(self, cmd_fmt: str):
        if self._clip_text:
            self.action_requested.emit(cmd_fmt.format(text=self._clip_text[:800]))
        self.hide()

    def show_clipboard(self, text: str):
        self._clip_text = text
        preview = text[:58].replace('\n', ' ')
        if len(text) > 58:
            preview += "…"
        self._preview.setText(f'"{preview}"')
        self.show(); self.raise_()
        self._dismiss_timer.start(8000)


class PluginSettingsOverlay(QWidget):
    """Floating overlay — renders per-plugin settings forms.

    Fully generic: it iterates the settings schemas a plugin declared via its
    PLUGIN_SETTINGS constant (delivered by PluginRegistry.settings_schemas) and
    builds a form for each. It knows NOTHING about any specific plugin, so the
    core stays clean and plugins remain pure drop-in — install a plugin that
    declares fields (e.g. the 3D-printer suite) and its section appears here;
    install none and this panel simply says there's nothing to configure.
    """

    _test_done = pyqtSignal(str, bool, str)   # namespace, ok, message
    _OW = 460

    def __init__(self, sections: list[dict], parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            PluginSettingsOverlay {{
                background: rgba(0, 6, 10, 245);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)
        self._sections = sections or []
        self._widgets: dict[tuple, object] = {}    # (namespace, key) -> input widget
        self._types:   dict[tuple, str]    = {}     # (namespace, key) -> field type
        self._status_labels: dict[str, QLabel] = {} # namespace -> status QLabel
        self._test_done.connect(self._on_test_done)

        self._fs = (f"QLineEdit {{ background: #000d12; color: {C.TEXT}; "
                    f"border: 1px solid {C.BORDER}; border-radius: 3px; padding: 4px 8px; }}"
                    f"QLineEdit:focus {{ border: 1px solid {C.PRI}; }}")

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 16)
        root.setSpacing(8)

        root.addWidget(self._lbl("⚙  PLUGIN SETTINGS", 12, True))
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        root.addWidget(sep)

        if not self._sections:
            root.addWidget(self._lbl(
                "No configurable plugins are installed.\nDrop a plugin that needs "
                "settings (like the 3D-printer suite) into the plugins folder and "
                "it will show up here.", 9, color=C.TEXT_DIM))
        else:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setStyleSheet("QScrollArea { background: transparent; }")
            inner = QWidget()
            inner.setStyleSheet("background: transparent;")
            form = QVBoxLayout(inner)
            form.setContentsMargins(0, 0, 6, 0)
            form.setSpacing(6)
            for sec in self._sections:
                self._build_section(form, sec)
            form.addStretch(1)
            scroll.setWidget(inner)
            root.addWidget(scroll, 1)

        # ── bottom buttons ───────────────────────────────────────────────────
        btn_row = QHBoxLayout(); btn_row.setSpacing(8)
        if self._sections:
            save_btn = QPushButton("▸  SAVE")
            save_btn.setFixedHeight(34)
            save_btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
            save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            save_btn.setStyleSheet(f"""
                QPushButton {{ background: transparent; color: {C.PRI};
                    border: 1px solid {C.PRI_DIM}; border-radius: 3px; }}
                QPushButton:hover {{ background: {C.PRI_GHO}; border: 1px solid {C.PRI}; }}
            """)
            save_btn.clicked.connect(self._save_all)
            btn_row.addWidget(save_btn)

        close_btn = QPushButton("CLOSE")
        close_btn.setFixedHeight(34)
        close_btn.setFont(QFont("Courier New", 9))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px; }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        close_btn.clicked.connect(self.hide)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

    # ── helpers ───────────────────────────────────────────────────────────────
    def _lbl(self, txt, fs=9, bold=False, color=C.PRI,
             align=Qt.AlignmentFlag.AlignLeft):
        w = QLabel(txt); w.setAlignment(align); w.setWordWrap(True)
        w.setFont(QFont("Courier New", fs,
                        QFont.Weight.Bold if bold else QFont.Weight.Normal))
        w.setStyleSheet(f"color: {color}; background: transparent;")
        return w

    def _build_section(self, form: QVBoxLayout, sec: dict):
        ns     = sec.get("namespace") or sec.get("plugin") or "plugin"
        title  = sec.get("title") or ns
        fields = sec.get("fields") or []
        values = sec.get("values") or {}

        form.addSpacing(4)
        form.addWidget(self._lbl(title, 10, True, C.PRI))

        for field in fields:
            if not isinstance(field, dict) or not field.get("key"):
                continue
            key   = field["key"]
            ftype = (field.get("type") or "text").lower()
            label = field.get("label") or key
            default = field.get("default")
            stored  = values.get(key, default)

            form.addWidget(self._lbl(label.upper(), 8, color=C.TEXT_DIM))

            if ftype == "choice":
                w = QComboBox()
                w.addItems([str(o) for o in field.get("options", [])])
                w.setFont(QFont("Courier New", 9))
                w.setFixedHeight(30)
                w.setStyleSheet(
                    f"QComboBox {{ background: #000d12; color: {C.TEXT}; "
                    f"border: 1px solid {C.BORDER}; border-radius: 3px; padding: 2px 8px; }}"
                    f"QComboBox QAbstractItemView {{ background: #000d12; color: {C.TEXT}; "
                    f"selection-background-color: {C.PRI_GHO}; }}")
                if stored is not None:
                    w.setCurrentText(str(stored))
            elif ftype == "toggle":
                w = QPushButton()
                w.setCheckable(True)
                w.setChecked(bool(stored))
                w.setFixedHeight(28)
                w.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
                w.setCursor(Qt.CursorShape.PointingHandCursor)
                self._style_toggle(w)
                w.toggled.connect(lambda _=False, b=w: self._style_toggle(b))
            else:  # text / password
                w = QLineEdit("" if stored is None else str(stored))
                w.setFont(QFont("Courier New", 10))
                w.setFixedHeight(30)
                w.setStyleSheet(self._fs)
                if field.get("placeholder"):
                    w.setPlaceholderText(str(field["placeholder"]))
                if ftype == "password":
                    w.setEchoMode(QLineEdit.EchoMode.Password)

            self._widgets[(ns, key)] = w
            self._types[(ns, key)]   = ftype
            form.addWidget(w)

        # optional test/connect action button + status line
        action = sec.get("action")
        if isinstance(action, dict) and callable(action.get("run")):
            form.addSpacing(2)
            ab = QPushButton(str(action.get("label") or "TEST"))
            ab.setFixedHeight(30)
            ab.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
            ab.setCursor(Qt.CursorShape.PointingHandCursor)
            ab.setStyleSheet(f"""
                QPushButton {{ background: #00091a; color: {C.PRI};
                    border: 1px solid {C.PRI_DIM}; border-radius: 3px; }}
                QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}
            """)
            ab.clicked.connect(lambda _=False, n=ns: self._run_action(n))
            form.addWidget(ab)

        status = self._lbl("", 8, color=C.TEXT_DIM)
        self._status_labels[ns] = status
        form.addWidget(status)

        line = QFrame(); line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet(f"color: {C.BORDER}; margin: 4px 0;")
        form.addWidget(line)

    def _style_toggle(self, btn: QPushButton):
        on = btn.isChecked()
        btn.setText("ON" if on else "OFF")
        if on:
            btn.setStyleSheet(f"QPushButton {{ background: {C.PRI_GHO}; color: {C.PRI}; "
                              f"border: 1px solid {C.PRI}; border-radius: 3px; }}")
        else:
            btn.setStyleSheet(f"QPushButton {{ background: transparent; color: {C.TEXT_MED}; "
                              f"border: 1px solid {C.BORDER}; border-radius: 3px; }}")

    # ── data ──────────────────────────────────────────────────────────────────
    def _gather(self, ns: str) -> dict:
        out = {}
        for (n, key), w in self._widgets.items():
            if n != ns:
                continue
            t = self._types.get((n, key), "text")
            if t == "choice":
                out[key] = w.currentText()
            elif t == "toggle":
                out[key] = w.isChecked()
            else:
                out[key] = w.text().strip()
        return out

    def _save_ns(self, ns: str):
        from memory.config_manager import save_plugin_config
        save_plugin_config(ns, self._gather(ns))

    def _save_all(self):
        for sec in self._sections:
            ns = sec.get("namespace") or sec.get("plugin")
            if ns:
                self._save_ns(ns)
                lbl = self._status_labels.get(ns)
                if lbl:
                    lbl.setText("Saved ✓")
                    lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")

    def _run_action(self, ns: str):
        sec = next((s for s in self._sections
                    if (s.get("namespace") or s.get("plugin")) == ns), None)
        if not sec:
            return
        run_fn = (sec.get("action") or {}).get("run")
        if not callable(run_fn):
            return
        self._save_ns(ns)                 # persist what the user typed before testing
        values = self._gather(ns)
        lbl = self._status_labels.get(ns)
        if lbl:
            lbl.setText("Testing…")
            lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")

        def worker():
            try:
                res = run_fn(values)
                if isinstance(res, tuple) and len(res) == 2:
                    ok, msg = bool(res[0]), str(res[1])
                else:
                    ok, msg = bool(res), str(res)
            except Exception as e:
                ok, msg = False, str(e)
            self._test_done.emit(ns, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_test_done(self, ns: str, ok: bool, msg: str):
        lbl = self._status_labels.get(ns)
        if not lbl:
            return
        lbl.setText(msg)
        color = C.PRI if ok else "#ff6b6b"
        lbl.setStyleSheet(f"color: {color}; background: transparent;")


class RemoteKeyOverlay(QWidget):
    """Floating overlay — QR code for instant phone pairing + manual key fallback."""

    closed = pyqtSignal()

    _OW, _OH = 400, 465

    def __init__(self, url: str, key: str, auto_login_url: str = "",
                 manual_url: str = "", expiry_secs: int = 600, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            RemoteKeyOverlay {{
                background: rgba(0, 4, 12, 0.95);
                border: 1px solid {C.BORDER_B};
                border-radius: 14px;
            }}
        """)
        self._expiry          = time.time() + expiry_secs
        self._on_new_key      = None
        self._auto_login_url  = auto_login_url
        self._manual_url      = manual_url or url

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 16, 24, 16)
        lay.setSpacing(5)

        def _lbl(txt, fs=9, bold=False, color=C.PRI,
                 align=Qt.AlignmentFlag.AlignCenter):
            w = QLabel(txt)
            w.setAlignment(align)
            w.setFont(QFont("Courier New", fs,
                            QFont.Weight.Bold if bold else QFont.Weight.Normal))
            w.setStyleSheet(f"color: {color}; background: transparent;")
            w.setWordWrap(True)
            return w

        lay.addWidget(_lbl("◈  REMOTE ACCESS", 12, True))
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 1px 0;")
        lay.addWidget(sep)

        # ── QR code ───────────────────────────────────────────────────────────
        self._qr_label = QLabel()
        self._qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._qr_label.setFixedSize(176, 176)
        self._qr_label.setStyleSheet(
            "background: white; border-radius: 10px; padding: 4px;"
        )
        qr_row = QHBoxLayout()
        qr_row.addStretch()
        qr_row.addWidget(self._qr_label)
        qr_row.addStretch()
        lay.addLayout(qr_row)

        self._update_qr(auto_login_url)

        lay.addWidget(_lbl("Scan with phone camera to connect instantly", 8, color=C.TEXT_DIM))

        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"color: {C.BORDER}; margin: 1px 0;")
        lay.addWidget(sep2)

        lay.addWidget(_lbl("Or enter manually:", 7, color=C.TEXT_DIM,
                           align=Qt.AlignmentFlag.AlignLeft))

        self._url_lbl = QLabel(self._manual_url)
        self._url_lbl.setFont(QFont("Courier New", 8))
        self._url_lbl.setStyleSheet(f"color: {C.PRI_DIM}; background: transparent;")
        self._url_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._url_lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self._url_lbl)

        self._key_lbl = QLabel(key)
        self._key_lbl.setFont(QFont("Courier New", 28, QFont.Weight.Bold))
        self._key_lbl.setStyleSheet(f"""
            color: {C.ACC};
            background: {C.PANEL2};
            border: 1px solid {C.BORDER_B};
            border-radius: 8px;
            padding: 6px 4px;
            letter-spacing: 10px;
        """)
        self._key_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._key_lbl)

        self._timer_lbl = QLabel()
        self._timer_lbl.setFont(QFont("Courier New", 8))
        self._timer_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        self._timer_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._timer_lbl)

        btn_row = QHBoxLayout(); btn_row.setSpacing(8)
        new_btn = QPushButton("NEW KEY")
        new_btn.setFixedHeight(32)
        new_btn.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        new_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL}; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 5px;
            }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border: 1px solid {C.PRI}; }}
        """)
        new_btn.clicked.connect(self._refresh_key)
        btn_row.addWidget(new_btn)

        close_btn = QPushButton("DISMISS")
        close_btn.setFixedHeight(32)
        close_btn.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 5px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}
        """)
        close_btn.clicked.connect(self._do_close)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

        self._ctimer = QTimer(self)
        self._ctimer.timeout.connect(self._tick)
        self._ctimer.start(1000)
        self._tick()

    def set_new_key_callback(self, fn) -> None:
        self._on_new_key = fn

    def _update_qr(self, url: str) -> None:
        if not url:
            self._qr_label.setText("—")
            return
        try:
            import qrcode as _qrmod
            from io import BytesIO
            qr = _qrmod.QRCode(
                box_size=5, border=2,
                error_correction=_qrmod.constants.ERROR_CORRECT_M,
            )
            qr.add_data(url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white")
            buf = BytesIO()
            img.save(buf, format="PNG")
            px = QPixmap()
            px.loadFromData(buf.getvalue())
            self._qr_label.setPixmap(
                px.scaled(170, 170,
                          Qt.AspectRatioMode.KeepAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)
            )
        except ImportError:
            self._qr_label.setText("pip install\nqrcode[pil]")
            self._qr_label.setFont(QFont("Courier New", 8))
            self._qr_label.setStyleSheet(
                "color: #888; background: white; border-radius: 10px; padding: 4px;"
            )
        except Exception:
            self._qr_label.setText(url[:28])
            self._qr_label.setFont(QFont("Courier New", 7))
            self._qr_label.setStyleSheet(
                f"color: {C.PRI}; background: white; border-radius: 10px; padding: 4px;"
            )

    def _tick(self):
        remaining = max(0, int(self._expiry - time.time()))
        m, s = divmod(remaining, 60)
        self._timer_lbl.setText(f"Key expires in  {m:02d}:{s:02d}")
        if remaining == 0:
            self._do_close()

    def mark_connected(self) -> None:
        """Call from any thread when a phone successfully connects."""
        self._ctimer.stop()
        self._key_lbl.setText("CONNECTED")
        self._key_lbl.setStyleSheet(f"""
            color: {C.GREEN};
            background: rgba(34,197,94,0.08);
            border: 2px solid rgba(34,197,94,0.4);
            border-radius: 8px;
            padding: 6px 4px;
            letter-spacing: 4px;
        """)
        self._qr_label.setText("✓")
        self._qr_label.setFont(QFont("Courier New", 54, QFont.Weight.Bold))
        self._qr_label.setStyleSheet(
            "color: #00ff88; background: #001a0d; border-radius: 10px;"
        )
        self._timer_lbl.setText("Phone connected — SHAVIS ready")
        self._timer_lbl.setStyleSheet(f"color: {C.GREEN}; background: transparent;")

    def _refresh_key(self):
        if self._on_new_key:
            result = self._on_new_key()
            if result:
                url    = result[0]
                key    = result[1]
                auto   = result[2] if len(result) >= 3 else ""
                manual = result[3] if len(result) >= 4 else url
                self._manual_url     = manual or url
                self._url_lbl.setText(self._manual_url)
                self._key_lbl.setText(key)
                self._auto_login_url = auto
                self._update_qr(auto or url)
                self._expiry = time.time() + 600
                self._key_lbl.setStyleSheet(f"""
                    color: {C.ACC};
                    background: {C.PANEL2};
                    border: 1px solid {C.BORDER_B};
                    border-radius: 8px;
                    padding: 6px 4px;
                    letter-spacing: 10px;
                """)
                self._timer_lbl.setStyleSheet(
                    f"color: {C.TEXT_MED}; background: transparent;"
                )
                self._ctimer.start(1000)
                self._tick()

    def _do_close(self):
        self._ctimer.stop()
        self.hide()
        self.closed.emit()


class _ToastBanner(QFrame):
    """Non-blocking animated SI notification pill anchored at top-center of HUD."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setStyleSheet(f"""
            _ToastBanner {{
                background: rgba(7, 18, 30, 240);
                border: 1px solid {C.PRI};
                border-radius: 14px;
            }}
        """)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 7, 14, 7)
        lay.setSpacing(8)
        self._dot = QLabel("✦")
        self._dot.setFont(QFont("Segoe UI" if _OS == "Windows" else "Courier New", 10, QFont.Weight.Bold))
        self._dot.setStyleSheet(f"color: {C.GREEN}; background: transparent; border: none;")
        lay.addWidget(self._dot)
        self._lbl = QLabel("")
        self._lbl.setFont(QFont("Segoe UI" if _OS == "Windows" else "Courier New", 9, QFont.Weight.Bold))
        self._lbl.setStyleSheet(f"color: {C.WHITE}; background: transparent; border: none;")
        lay.addWidget(self._lbl)
        self._hide_tmr = QTimer(self)
        self._hide_tmr.setSingleShot(True)
        self._hide_tmr.timeout.connect(self.hide)
        self.hide()

    def pop(self, message: str, duration_ms: int = 3400):
        self._lbl.setText(message)
        self.setStyleSheet(f"""
            _ToastBanner {{
                background: rgba(7, 18, 30, 240);
                border: 1px solid {C.PRI};
                border-radius: 14px;
            }}
        """)
        self.adjustSize()
        self.show()
        self.raise_()
        self._hide_tmr.start(duration_ms)


class MainWindow(QMainWindow):
    _log_sig        = pyqtSignal(str)
    _state_sig      = pyqtSignal(str)
    _content_sig    = pyqtSignal(str, str)   # (title, text) — thread-safe content display
    _reconfig_sig   = pyqtSignal()           # trigger setup overlay from any thread
    _camera_sig     = pyqtSignal(bytes)      # show camera frame preview (small overlay)
    _cam_stream_sig = pyqtSignal(bool)       # True=start live stream, False=stop
    _cam_frame_sig  = pyqtSignal(bytes)      # live camera frame → HUD area
    _clipboard_sig  = pyqtSignal(str)        # clipboard text changed (thread-safe)
    _confirm_sig    = pyqtSignal(str, str)   # (title, detail) — irreversible-action gate
    _confirm_hide_sig = pyqtSignal()
    _wake_dl_sig    = pyqtSignal(bool, str)  # wake-word install finished (ok, message)
    _quiz_sig       = pyqtSignal(str, object, object)  # (topic, questions, grader)
    _quiz_hide_sig  = pyqtSignal()
    _review_sig     = pyqtSignal(str, str, object, object)  # document review payload
    _skills_sig     = pyqtSignal()           # open Skills Hub overlay from any thread
    _skills_changed_sig = pyqtSignal(str)    # live skill install/toggle toast + store refresh
    _ota_result_sig = pyqtSignal(object, bool)  # (update_info_dict, is_manual)
    _apps_sig        = pyqtSignal(list)
    _video_open_sig  = pyqtSignal(str, str, bool, str)
    _image_open_sig  = pyqtSignal(str, str)
    _video_close_sig = pyqtSignal()
    _video_mute_sig  = pyqtSignal(bool)
    _video_seek_sig  = pyqtSignal(float, bool)
    _video_pause_sig = pyqtSignal(bool)
    def __init__(self, face_path: str):
        super().__init__()
        self._face_path = face_path
        # Load customization from config
        _cfg = _read_full_config()
        self._assistant_name: str = (_cfg.get("assistant_name") or "SHAVIS").strip()
        _display = self._assistant_name.upper()
        # Apply the saved UI colour BEFORE panels/stylesheets are built
        _ui_color = (_cfg.get("ui_color") or "").strip()
        if _ui_color and _ui_color.lower() != DEFAULT_UI_COLOR:
            apply_ui_accent(_ui_color)
        self.setWindowTitle(f"{_display} — {APP_VERSION}")
        self._ico_path = _ensure_shavis_icon_path()
        if self._ico_path is not None:
            self._app_icon = QIcon(str(self._ico_path))
            self.setWindowIcon(self._app_icon)
            app = QApplication.instance()
            if app is not None and app.windowIcon().isNull():
                app.setWindowIcon(self._app_icon)
        else:
            self._app_icon = QIcon()
        self._win32_icon_applied = False
        self.setMinimumSize(_MIN_W, _MIN_H)
        self.resize(_DEFAULT_W, _DEFAULT_H)
        screen = QApplication.primaryScreen().availableGeometry()
        self.move(
            (screen.width()  - _DEFAULT_W) // 2,
            (screen.height() - _DEFAULT_H) // 2,
        )
        self.on_text_command   = None
        self.on_remote_clicked = None   # callable: () -> (url, key) | None
        self.on_interrupt      = None   # callable: () -> None — stop SHAVIS mid-speech
        self.on_voice_change   = None   # callable: () -> None — rebuild session with new voice
        self.on_audio_device_change = None  # callable: () -> None — reopen audio streams
        self.on_mic_dsp_change = None   # callable: (profile: dict) -> None — live mic boost/DSP update
        self.on_mic_test_pause = None   # callable: (paused: bool) -> None — yield mic while calibrating
        self.on_call_hold      = None   # callable: (held: bool) -> None — hold mic during WhatsApp AI call
        self._confirm_overlay  = None   # live ConfirmBanner, if one is on screen
        self.get_plugins       = None   # callable: () -> list[dict], set by ShavisLive
        self.get_plugin_settings = None # callable: () -> list[dict] settings schemas, set by ShavisLive
        self.on_wake_toggle    = None   # callable: (enable: bool) -> str, set by ShavisLive
        self.on_wake_manual    = None   # callable: () -> None — manual sleep/wake
        self.on_wake_config_changed = None  # callable: (cfg: dict) -> None
        self.wake_telemetry    = None   # callable: () -> dict
        self.on_push_to_talk   = None   # callable: (enable: bool) -> str scope
        self.ptt_hold          = None   # callable: (held: bool) -> None — windowed chord
        self.wake_get_state    = None   # callable: () -> dict {enabled, awake, ready}
        self._muted            = False
        self._current_file: str | None = None
        self._remote_overlay: RemoteKeyOverlay | None = None
        self._customize_overlay: CustomizeOverlay | None = None
        central = HudRoot()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._header_widget = self._build_header()
        root.addWidget(self._header_widget)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self._left_panel = self._build_left_panel()
        body.addWidget(self._left_panel, stretch=0)
        # Center column: HUD + resizable content panel via QSplitter
        self.hud = HudCanvas(face_path, _display)
        self.hud.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._content_panel = self._build_content_panel()
        self._quiz_panel = self._build_quiz_panel()
        # Live camera container — replaces HUD when camera stream is active
        _cam_cont = QWidget()
        _cam_cont.setStyleSheet("background: #000308;")
        _cam_v = QVBoxLayout(_cam_cont)
        _cam_v.setContentsMargins(0, 0, 0, 0)
        _cam_v.setSpacing(0)
        _cam_hdr = QHBoxLayout()
        _cam_hdr.setContentsMargins(8, 5, 8, 5)
        _cam_title = QLabel("◈  CAMERA FEED")
        _cam_title.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        _cam_title.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        _cam_hdr.addWidget(_cam_title)
        _cam_hdr.addStretch()
        _cam_x = QPushButton("✕  CLOSE")
        _cam_x.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        _cam_x.setCursor(Qt.CursorShape.PointingHandCursor)
        _cam_x.setStyleSheet(f"""
            QPushButton {{
                color: {C.TEXT_DIM}; background: transparent;
                border: none; padding: 2px 6px;
            }}
            QPushButton:hover {{ color: {C.PRI}; }}
        """)
        _cam_x.clicked.connect(self.stop_camera_stream)
        _cam_hdr.addWidget(_cam_x)
        _cam_v.addLayout(_cam_hdr)
        self._cam_live_lbl = QLabel()
        self._cam_live_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._cam_live_lbl.setStyleSheet("background: transparent;")
        self._cam_live_lbl.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        _cam_v.addWidget(self._cam_live_lbl, stretch=1)
        # HUD Video & Image container (stack page 2)
        self._video_on = False
        self._video_split = False
        self._video_auto_muted = False
        self._video_kind = "video"
        self._video_pos_ms = 0
        self._video_dur_ms = 0
        self._video_paused = False
        self._video_title_str = ""
        self._video_player = None
        self._video_sound = None
        self._video_audio = None
        self._video_audio2 = None
        self._video_item = None
        self._video_cont = QWidget()
        self._video_cont.setStyleSheet(f"background: {C.BG};")
        _vid_v = QVBoxLayout(self._video_cont)
        _vid_v.setContentsMargins(8, 6, 8, 8)
        _vid_v.setSpacing(4)
        _vid_hdr = QHBoxLayout()
        self._video_title = QLabel("▶  VIDEO")
        self._video_title.setFont(px_font(10, QFont.Weight.DemiBold, spacing=1.5))
        self._video_title.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        _vid_hdr.addWidget(self._video_title)
        _vid_hdr.addStretch()
        def _vbtn(txt):
            b = QPushButton(txt)
            b.setFont(px_font(9, QFont.Weight.DemiBold, spacing=1.0))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(f"QPushButton {{ color: {C.TEXT_MED}; background: transparent; border: 1px solid {C.BORDER}; border-radius: 6px; padding: 2px 8px; }}"
                            f"QPushButton:hover {{ color: {C.WHITE}; border-color: {C.PRI}; }}")
            return b
        self._video_mute_btn = _vbtn("🔇 SOUND OFF")
        self._video_mute_btn.clicked.connect(self._toggle_video_mute)
        _vid_hdr.addWidget(self._video_mute_btn)
        _vid_x = _vbtn("✕ CLOSE")
        _vid_x.clicked.connect(self.stop_video)
        _vid_hdr.addWidget(_vid_x)
        _vid_v.addLayout(_vid_hdr)
        self._video_scene = QGraphicsScene(self)
        self._image_item = QGraphicsPixmapItem()
        self._image_item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self._image_item.setVisible(False)
        self._video_scene.addItem(self._image_item)
        self._video_widget = QGraphicsView(self._video_scene)
        self._video_widget.setStyleSheet("background: #000; border: none;")
        self._video_widget.setFrameShape(QGraphicsView.Shape.NoFrame)
        self._video_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._video_widget.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._video_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        _vid_v.addWidget(self._video_widget, stretch=1)
        if HAVE_VIDEO:
            self._video_item = QGraphicsVideoItem()
            self._video_scene.addItem(self._video_item)
            self._video_audio = QAudioOutput()
            self._video_audio.setMuted(True)
            self._video_player = QMediaPlayer()
            self._video_player.setVideoOutput(self._video_item)
            self._video_item.nativeSizeChanged.connect(self._fit_video)
            self._video_player.setAudioOutput(self._video_audio)
            self._video_player.errorOccurred.connect(self._on_video_error)
            self._video_player.positionChanged.connect(self._on_video_position)
            self._video_player.durationChanged.connect(self._on_video_duration)
            self._video_player.playbackStateChanged.connect(self._on_video_playback)
            self._video_audio2 = QAudioOutput()
            self._video_audio2.setMuted(True)
            self._video_sound = QMediaPlayer()
            self._video_sound.setAudioOutput(self._video_audio2)
            self._video_sound.errorOccurred.connect(self._on_video_error)
            self._video_sync = QTimer(self)
            self._video_sync.setInterval(800)
            self._video_sync.timeout.connect(self._keep_video_in_sync)

        # Stack: 0 = animated HUD, 1 = live camera, 2 = HUD video / image
        self._hud_cam_stack = QStackedWidget()
        self._hud_cam_stack.addWidget(self.hud)
        self._hud_cam_stack.addWidget(_cam_cont)
        self._hud_cam_stack.addWidget(self._video_cont)
        self._center_split = QSplitter(Qt.Orientation.Vertical)
        self._center_split.setStyleSheet(f"""
            QSplitter::handle {{
                background: {C.BORDER};
                height: 4px;
            }}
            QSplitter::handle:hover {{
                background: {C.PRI_DIM};
            }}
        """)
        self._center_split.addWidget(self._hud_cam_stack)
        self._center_split.addWidget(self._content_panel)
        self._center_split.addWidget(self._quiz_panel)
        self._extra_settings = ExtraSettingsOverlay(self)
        self._extra_settings.hide()
        self._extra_settings.resize(400, 300)
        

        self._center_split.setStretchFactor(0, 3)
        self._center_split.setStretchFactor(1, 1)
        self._center_split.setCollapsible(0, False)
        body.addWidget(self._center_split, stretch=5)
        self._right_panel = self._build_right_panel()
        body.addWidget(self._right_panel, stretch=0)
        root.addLayout(body, stretch=1)
        root.addWidget(self._build_footer())
        # Quick-access drawer (floating overlay, built after central widget layout is done)
        self._quick_drawer = self._build_quick_drawer()
        self._update_autostart_btn(self._check_autostart())
        from memory.config_manager import get_brief_enabled as _gbe
        self._update_brief_btn(_gbe())
        self._clock_tmr = QTimer(self)
        self._clock_tmr.timeout.connect(self._tick_clock)
        self._clock_tmr.start(1000)
        self._tick_clock()
        # Metric update timer
        self._metric_tmr = QTimer(self)
        self._metric_tmr.timeout.connect(self._update_metrics)
        self._metric_tmr.start(2000)
        self._update_metrics()
        self._log_sig.connect(self._log.append_log)
        self._state_sig.connect(self._apply_state)
        self._content_sig.connect(self._show_content)
        self._reconfig_sig.connect(self._show_setup)
        self._camera_sig.connect(self._show_camera_frame)
        self._confirm_sig.connect(self._show_confirm_banner)
        self._confirm_hide_sig.connect(self._hide_confirm_banner)
        self._cam_stream_sig.connect(self._on_cam_stream)
        self._cam_frame_sig.connect(self._on_cam_frame)
        self._clipboard_sig.connect(self._show_clipboard_panel)
        self._wake_dl_sig.connect(self._on_wake_install_done)
        self._quiz_sig.connect(self._show_quiz)
        self._quiz_hide_sig.connect(self._hide_quiz)
        self._review_sig.connect(self._show_review)
        self._skills_sig.connect(self._open_skills_hub)
        self._skills_changed_sig.connect(self._on_skills_changed)
        self._ota_result_sig.connect(self._on_ota_result)
        self._apps_sig.connect(self._on_apps)
        self._video_open_sig.connect(self._on_video_open)
        self._image_open_sig.connect(self._on_image_open)
        self._video_close_sig.connect(self._on_video_close)
        self._video_mute_sig.connect(self._on_video_mute)
        self._video_seek_sig.connect(self._on_video_seek)
        self._video_pause_sig.connect(self._on_video_pause)
        self._ota_overlay = None
        self._about_overlay = None
        self._appearance_overlay = None
        self._providers_overlay = None
        QTimer.singleShot(4500, lambda: self._check_ota_updates(manual=False))
        self._cam_stop = threading.Event()
        self._cam_preview = _CameraPreview(self.centralWidget())
        self._toast_banner = _ToastBanner(self.centralWidget())
        self._clipboard_panel = ClipboardPanel(self.centralWidget())
        self._clipboard_panel.action_requested.connect(self._on_clipboard_action)
        QApplication.clipboard().dataChanged.connect(self._on_clipboard_changed)
        self._last_bridge_id = ""
        self._bridge_timer = QTimer(self)
        self._bridge_timer.timeout.connect(self._poll_ui_bridge)
        self._bridge_timer.start(900)
        self._lock_screen = LockScreen(self.centralWidget())
        self._overlay: SetupOverlay | None = None
        self._command_palette_overlay: CommandPaletteOverlay | None = None
        self._skills_hub_overlay = None
        self._ready = self._check_config()
        if not self._ready:
            self._show_setup()
        sc_mute = QShortcut(QKeySequence("F4"), self)
        sc_mute.activated.connect(self._toggle_mute)
        sc_full = QShortcut(QKeySequence("F11"), self)
        sc_full.activated.connect(self._toggle_fullscreen)
        sc_intr = QShortcut(QKeySequence("Escape"), self)
        sc_intr.activated.connect(self._do_interrupt)
        sc_cmd = QShortcut(QKeySequence("Ctrl+K"), self)
        sc_cmd.activated.connect(self._open_command_palette)
        sc_skills = QShortcut(QKeySequence("Ctrl+Shift+S"), self)
        sc_skills.activated.connect(self._open_skills_hub)
        sc_theme = QShortcut(QKeySequence("Ctrl+T"), self)
        sc_theme.activated.connect(self._cycle_theme)
        sc_lock = QShortcut(QKeySequence("Ctrl+L"), self)
        sc_lock.activated.connect(self._lock_now)
        LOOK.on_change(lambda _k: self._on_look_changed(_k))
        QTimer.singleShot(50, self._update_connectors)
        QTimer.singleShot(250, self._start_boot)
    def _show_camera_frame(self, img_bytes: bytes):
        """Slot — display camera preview overlay (main thread)."""
        self._cam_preview.show_frame(img_bytes)
        cw = self.centralWidget()
        pw = _CameraPreview._W
        ph = self._cam_preview.height()
        self._cam_preview.setGeometry(
            cw.width() - _RIGHT_W - pw - 12,
            cw.height() - ph - 28,
            pw, ph,
        )
    # --- Live camera stream in HUD area ------------------------------------
    def _on_cam_stream(self, start: bool) -> None:
        if start:
            self._hud_cam_stack.setCurrentIndex(1)
        else:
            self._hud_cam_stack.setCurrentIndex(0)
            self._cam_live_lbl.clear()
    def _on_cam_frame(self, data: bytes) -> None:
        px = QPixmap()
        px.loadFromData(data)
        if not px.isNull():
            w, h = self._cam_live_lbl.width(), self._cam_live_lbl.height()
            if w > 1 and h > 1:
                self._cam_live_lbl.setPixmap(
                    px.scaled(w, h,
                              Qt.AspectRatioMode.KeepAspectRatio,
                              Qt.TransformationMode.SmoothTransformation)
                )
    def start_camera_stream(self) -> None:
        self._cam_stop.clear()
        self._cam_stream_sig.emit(True)
        t = threading.Thread(target=self._cam_loop, daemon=True, name="cam-stream")
        t.start()
    def _cam_loop(self) -> None:
        try:
            import cv2
            # Reuse camera index detected by screen_processor (cached in api_keys.json)
            cam_idx = 0
            try:
                import json as _j
                cfg = _j.loads((CONFIG_DIR / "api_keys.json").read_text())
                cam_idx = int(cfg.get("camera_index", 0))
            except Exception:
                pass
            try:
                backend = cv2.CAP_DSHOW if _OS == "Windows" else cv2.CAP_ANY
            except AttributeError:
                backend = 0
            cap = cv2.VideoCapture(cam_idx, backend)
            if not cap.isOpened():
                cap = cv2.VideoCapture(0)
            if not cap.isOpened():
                return
            # warm-up frames
            for _ in range(5):
                cap.read()
            while not self._cam_stop.wait(0.033) and cap.isOpened():
                ret, frame = cap.read()
                if ret and frame is not None:
                    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 65])
                    self._cam_frame_sig.emit(buf.tobytes())
            cap.release()
        except Exception as e:
            print(f"[Camera] Stream error: {e}")
        finally:
            self._cam_stream_sig.emit(False)
    def stop_camera_stream(self) -> None:
        self._cam_stop.set()
    # ------------------------------------------------------------------
    # Icon generation — arc-reactor style, rendered with Pillow
    # ------------------------------------------------------------------
    @staticmethod
    def _build_shavis_icon(out_path: Path) -> bool:
        """
        Render a SHAVIS arc-reactor icon at 4× resolution and downsample
        for crisp results at all sizes. Saves a multi-res .ico to out_path.
        Returns True on success.
        """
        try:
            import math
            import PIL.Image
            import PIL.ImageDraw
            import PIL.ImageFilter
        except ImportError:
            return False
        CYAN   = (0, 212, 255)
        DIM    = (0, 100, 140)
        DARK   = (0, 6, 10)
        GLOW   = (0, 160, 200)
        WHITE  = (220, 240, 255)
        def _render(sz: int) -> PIL.Image.Image:
            S  = sz * 4                     # draw at 4× then downscale
            img = PIL.Image.new("RGBA", (S, S), (0, 0, 0, 0))
            d   = PIL.ImageDraw.Draw(img)
            cx = cy = S // 2
            # ── filled background circle ──────────────────────────────────
            R = S // 2 - 2
            d.ellipse([cx-R, cy-R, cx+R, cy+R], fill=(*DARK, 255))
            # ── outer border ring ─────────────────────────────────────────
            lw = max(2, S // 40)
            d.ellipse([cx-R, cy-R, cx+R, cy+R],
                      outline=(*CYAN, 220), width=lw)
            # ── mid decorative ring ───────────────────────────────────────
            R2 = int(R * 0.72)
            d.ellipse([cx-R2, cy-R2, cx+R2, cy+R2],
                      outline=(*DIM, 180), width=max(1, lw // 2))
            # ── 6 radial spokes (hex bolt) ────────────────────────────────
            R_inner = int(R * 0.30)
            R_outer = int(R * 0.62)
            spoke_w = max(1, S // 80)
            for i in range(6):
                angle = math.radians(i * 60 - 30)
                x1 = cx + int(R_inner * math.cos(angle))
                y1 = cy + int(R_inner * math.sin(angle))
                x2 = cx + int(R_outer * math.cos(angle))
                y2 = cy + int(R_outer * math.sin(angle))
                d.line([x1, y1, x2, y2], fill=(*GLOW, 200), width=spoke_w)
            # ── 6 tick marks on outer ring ────────────────────────────────
            for i in range(6):
                angle = math.radians(i * 60)
                for dr in range(lw * 2):
                    rx = (R - lw - dr)
                    d.point(
                        [cx + int(rx * math.cos(angle)),
                         cy + int(rx * math.sin(angle))],
                        fill=(*WHITE, 220),
                    )
            # ── inner glowing ring ────────────────────────────────────────
            Ri = int(R * 0.26)
            d.ellipse([cx-Ri, cy-Ri, cx+Ri, cy+Ri],
                      outline=(*CYAN, 255), width=max(2, lw))
            # ── bright glow soft blur applied before core ─────────────────
            # (draw a slightly larger cyan circle on a separate layer)
            glow_layer = PIL.Image.new("RGBA", (S, S), (0, 0, 0, 0))
            gd = PIL.ImageDraw.Draw(glow_layer)
            Rc = int(R * 0.13)
            gd.ellipse([cx-Rc*2, cy-Rc*2, cx+Rc*2, cy+Rc*2],
                       fill=(*CYAN, 110))
            glow_layer = glow_layer.filter(PIL.ImageFilter.GaussianBlur(S // 14))
            img = PIL.Image.alpha_composite(img, glow_layer)
            d   = PIL.ImageDraw.Draw(img)
            # ── core dot ──────────────────────────────────────────────────
            d.ellipse([cx-Rc, cy-Rc, cx+Rc, cy+Rc], fill=(*WHITE, 255))
            # ── downscale to target size ──────────────────────────────────
            return img.resize((sz, sz), PIL.Image.LANCZOS)
        try:
            sizes  = [256, 128, 64, 48, 32, 16]
            frames = [_render(s) for s in sizes]
            frames[0].save(
                out_path,
                format="ICO",
                append_images=frames[1:],
                sizes=[(s, s) for s in sizes],
            )
            return True
        except Exception as e:
            print(f"[Shortcut] ⚠️  Icon generation failed: {e}")
            return False
    @staticmethod
    def _create_lnk_windows(lnk: str, target: str, args: str,
                             work_dir: str, icon_loc: str) -> None:
        """
        Create a Windows .lnk shortcut WITHOUT launching PowerShell or cmd.
        Tries win32com (pywin32) first; falls back to wscript.exe + VBScript.
        wscript.exe is a GUI-mode host — it never opens a console window.
        """
        # ── Option 1: pywin32 (pure Python COM, zero subprocess) ──────────
        try:
            from win32com.client import Dispatch   # type: ignore
            sh = Dispatch("WScript.Shell")
            sc = sh.CreateShortCut(lnk)
            sc.TargetPath       = target
            sc.Arguments        = f'"{args}"'
            sc.WorkingDirectory = work_dir
            sc.Description      = "SHAVIS AI Assistant"
            sc.IconLocation     = icon_loc
            sc.save()
            return
        except ImportError:
            pass
        # ── Option 2: wscript.exe + VBScript (always available on Windows,
        #    GUI-mode executable — never opens a console window) ────────────
        vbs = "\n".join([
            'Set ws = CreateObject("WScript.Shell")',
            f'Set sc = ws.CreateShortcut("{lnk}")',
            f'sc.TargetPath = "{target}"',
            f'sc.Arguments = Chr(34) & "{args}" & Chr(34)',
            f'sc.WorkingDirectory = "{work_dir}"',
            'sc.Description = "SHAVIS AI Assistant"',
            f'sc.IconLocation = "{icon_loc}"',
            'sc.Save',
        ])
        import tempfile
        fd, tmp = tempfile.mkstemp(suffix=".vbs")
        try:
            with os.fdopen(fd, "w", encoding="utf-8-sig") as f:
                f.write(vbs)
            proc = subprocess.Popen(
                ["wscript.exe", "/nologo", tmp],
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW,
            )
            proc.wait(timeout=10)
        finally:
            try:
                os.unlink(tmp)
            except Exception:
                pass
    @staticmethod
    def _get_desktop_dir() -> Path:
        """
        Resolve the user's REAL desktop directory instead of assuming
        ~/Desktop, which breaks when:
          • OneDrive "Known Folder Move" relocates the desktop
            (C:/Users/x/OneDrive/Desktop) — very common on Win 10/11;
          • the XDG desktop is localized on Linux (~/Masaüstü,
            ~/Schreibtisch, ~/Bureau, …).
        Falls back to ~/Desktop only as a last resort.
        """
        home = Path.home()
        _os = platform.system()
        if _os == "Windows":
            # ── 1) SHGetKnownFolderPath(FOLDERID_Desktop) — the canonical
            #       answer; follows OneDrive redirection. No dependencies. ──
            try:
                import ctypes
                from ctypes import wintypes
                class _GUID(ctypes.Structure):
                    _fields_ = [("Data1", wintypes.DWORD),
                                ("Data2", wintypes.WORD),
                                ("Data3", wintypes.WORD),
                                ("Data4", ctypes.c_ubyte * 8)]
                # FOLDERID_Desktop {B4BFCC3A-DB2C-424C-B029-7FE99A87C641}
                fid = _GUID(0xB4BFCC3A, 0xDB2C, 0x424C,
                            (ctypes.c_ubyte * 8)(0xB0, 0x29, 0x7F, 0xE9,
                                                 0x9A, 0x87, 0xC6, 0x41))
                buf = ctypes.c_wchar_p()
                if ctypes.windll.shell32.SHGetKnownFolderPath(
                        ctypes.byref(fid), 0, None, ctypes.byref(buf)) == 0:
                    p = Path(buf.value)
                    ctypes.windll.ole32.CoTaskMemFree(buf)
                    if p.is_dir():
                        return p
            except Exception:
                pass
            # ── 2) Registry: User Shell Folders (may contain %VARS%) ──────
            try:
                import winreg
                with winreg.OpenKey(
                        winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion"
                        r"\Explorer\User Shell Folders") as key:
                    val, _t = winreg.QueryValueEx(key, "Desktop")
                p = Path(os.path.expandvars(val))
                if p.is_dir():
                    return p
            except Exception:
                pass
        elif _os == "Linux":
            # ── xdg-user-dir honours localized names (~/Masaüstü, …) ──────
            try:
                out = subprocess.run(["xdg-user-dir", "DESKTOP"],
                                     capture_output=True, text=True, timeout=5)
                p = Path(out.stdout.strip())
                if out.stdout.strip() and p != home and p.is_dir():
                    return p
            except Exception:
                pass
            try:
                cfg = home / ".config" / "user-dirs.dirs"
                for line in cfg.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line.startswith("XDG_DESKTOP_DIR"):
                        val = line.split("=", 1)[1].strip().strip('"')
                        p = Path(val.replace("$HOME", str(home)))
                        if p != home and p.is_dir():
                            return p
            except Exception:
                pass
        # macOS: ~/Desktop is always the real path (localization is
        # display-only). Everything else lands here as a last resort.
        return home / "Desktop"
    def _create_desktop_shortcut(self):
        """
        Create a desktop shortcut on Windows / macOS / Linux.
        Never opens a terminal, console, or PowerShell window on any platform.
        """
        import stat as _stat
        script  = Path(__file__).resolve().parent / "main.py"
        python  = Path(sys.executable)
        desktop = self._get_desktop_dir()
        # Arc-reactor icon (.ico — also exported as .png for Linux/macOS)
        ico_path = Path(__file__).resolve().parent / "config" / "shavis.ico"
        if not ico_path.exists():
            self._build_shavis_icon(ico_path)
        try:
            _os = platform.system()
            # ── Windows ───────────────────────────────────────────────────────
            if _os == "Windows":
                pythonw  = python.parent / "pythonw.exe"
                target   = str(pythonw if pythonw.exists() else python)
                lnk      = str(desktop / "SHAVIS.lnk")
                icon_loc = str(ico_path) if ico_path.exists() else f"{target},0"
                self._create_lnk_windows(lnk, target, str(script),
                                         str(script.parent), icon_loc)
            # ── macOS — proper .app bundle (no Terminal window) ───────────────
            elif _os == "Darwin":
                app     = desktop / "SHAVIS.app"
                mac_dir = app / "Contents" / "MacOS"
                res_dir = app / "Contents" / "Resources"
                mac_dir.mkdir(parents=True, exist_ok=True)
                res_dir.mkdir(exist_ok=True)
                # Launcher executable (bash — runs as background process,
                # macOS does NOT open Terminal for executables inside .app bundles)
                launcher = mac_dir / "SHAVIS"
                launcher.write_text(
                    "#!/usr/bin/env bash\n"
                    f'cd "{script.parent}"\n'
                    f'exec "{python}" "{script}"\n'
                )
                launcher.chmod(launcher.stat().st_mode
                               | _stat.S_IEXEC | _stat.S_IXGRP | _stat.S_IXOTH)
                # Minimal Info.plist (required for .app recognition)
                (app / "Contents" / "Info.plist").write_text(
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                    '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                    '<plist version="1.0"><dict>\n'
                    '  <key>CFBundleExecutable</key><string>SHAVIS</string>\n'
                    '  <key>CFBundleIdentifier</key>'
                    '<string>com.shavis.assistant</string>\n'
                    '  <key>CFBundleName</key><string>S.H.A.V.I.S.</string>\n'
                    '  <key>CFBundlePackageType</key><string>APPL</string>\n'
                    '  <key>CFBundleVersion</key><string>1.0</string>\n'
                    '</dict></plist>\n'
                )
                # Optional: copy icon as .icns (skip silently if Pillow is missing)
                try:
                    import PIL.Image
                    icns = res_dir / "AppIcon.icns"
                    PIL.Image.open(ico_path).save(icns, format="ICNS")
                    # Inject icon reference into plist
                    plist = app / "Contents" / "Info.plist"
                    txt = plist.read_text()
                    plist.write_text(
                        txt.replace(
                            '</dict></plist>',
                            '  <key>CFBundleIconFile</key>'
                            '<string>AppIcon</string>\n</dict></plist>\n',
                        )
                    )
                except Exception:
                    pass  # icon is optional
            # ── Linux — .desktop file (Terminal=false, no console) ────────────
            else:
                # Export .ico → .png for better desktop integration
                png_path = ico_path.with_suffix(".png")
                if not png_path.exists() and ico_path.exists():
                    try:
                        import PIL.Image
                        PIL.Image.open(ico_path).resize(
                            (256, 256), PIL.Image.LANCZOS
                        ).save(png_path, format="PNG")
                    except Exception:
                        png_path = ico_path  # fallback to .ico
                icon_line = f"Icon={png_path}\n" if png_path.exists() else ""
                desk = desktop / "SHAVIS.desktop"
                desk.write_text(
                    "[Desktop Entry]\n"
                    "Name=S.H.A.V.I.S.\n"
                    f"Exec={python} {script}\n"
                    f"Path={script.parent}\n"
                    "Type=Application\n"
                    "Terminal=false\n"
                    "Categories=Utility;\n"
                    + icon_line
                )
                desk.chmod(desk.stat().st_mode | 0o755)
            self._log.append_log("SYS: Desktop shortcut created.")
        except Exception as e:
            self._log.append_log(f"ERR: Shortcut failed — {e}")
    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()
    def showEvent(self, event):
        super().showEvent(event)
        if not getattr(self, "_win32_icon_applied", False):
            self._win32_icon_applied = True
            _apply_win32_window_icon(self, getattr(self, "_ico_path", None))
    def resizeEvent(self, event):
        super().resizeEvent(event)
        cw = self.centralWidget()
        if self._overlay and self._overlay.isVisible():
            ow, oh = 460, 390
            self._overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        if self._remote_overlay and self._remote_overlay.isVisible():
            ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
            self._remote_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        
        if hasattr(self, '_extra_settings') and self._extra_settings and self._extra_settings.isVisible():
            self._extra_settings.move((self.width() - self._extra_settings.width()) // 2,
                                      (self.height() - self._extra_settings.height()) // 2)
        if self._customize_overlay and self._customize_overlay.isVisible():
            ow, oh = CustomizeOverlay._OW, CustomizeOverlay._OH
            self._customize_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        # Camera preview — bottom-right corner of the center/HUD area
        pw = _CameraPreview._W
        ph = self._cam_preview.height() or _CameraPreview._H
        self._cam_preview.setGeometry(
            cw.width() - _RIGHT_W - pw - 12,
            cw.height() - ph - 28,
            pw, ph,
        )
        # Clipboard panel — bottom-center
        if hasattr(self, '_clipboard_panel') and self._clipboard_panel.isVisible():
            self._position_clipboard_panel()
        if hasattr(self, '_command_palette_overlay') and self._command_palette_overlay and self._command_palette_overlay.isVisible():
            ow, oh = self._command_palette_overlay.width(), self._command_palette_overlay.height()
            self._command_palette_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        if hasattr(self, '_skills_hub_overlay') and self._skills_hub_overlay and self._skills_hub_overlay.isVisible():
            ow = min(980, max(680, cw.width() - 36))
            oh = min(650, max(440, cw.height() - 32))
            self._skills_hub_overlay.setGeometry(
                (cw.width() - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        if hasattr(self, '_ota_overlay') and self._ota_overlay and self._ota_overlay.isVisible():
            self._ota_overlay.adjustSize()
            ow, oh = self._ota_overlay.width(), self._ota_overlay.height()
            self._ota_overlay.setGeometry(
                (cw.width() - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        if hasattr(self, '_about_overlay') and self._about_overlay and self._about_overlay.isVisible():
            self._about_overlay.adjustSize()
            ow, oh = self._about_overlay.width(), self._about_overlay.height()
            self._about_overlay.setGeometry(
                (cw.width() - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        # Quick drawer — reposition if open
        if hasattr(self, '_quick_drawer') and self._quick_drawer.isVisible():
            self._position_quick_drawer()
        if hasattr(self, '_toast_banner') and self._toast_banner.isVisible():
            self._position_toast_banner()
        if getattr(self, '_appearance_overlay', None) and self._appearance_overlay.isVisible():
            self._centre_overlay(self._appearance_overlay)
        if getattr(self, '_providers_overlay', None) and self._providers_overlay.isVisible():
            self._centre_overlay(self._providers_overlay)
        if getattr(self, '_pilot_overlay_panel', None) and self._pilot_overlay_panel.isVisible():
            self._centre_overlay(self._pilot_overlay_panel)
        self._fit_video()
        QTimer.singleShot(0, self._update_connectors)
    def _update_metrics(self):
        snap = _metrics.snapshot()
        cpu = snap["cpu"]
        mem = snap["mem"]
        net = snap["net"]
        gpu = snap["gpu"]
        tmp = snap["tmp"]
        net_str = f"{net*1024:.0f}KB/s" if net < 1.0 else f"{net:.1f}MB/s"

        self._g_cpu.set_value(cpu, f"{cpu:.0f}%")
        self._g_mem.set_value(mem, f"{mem:.0f}%")
        if gpu >= 0:
            self._g_gpu.set_value(gpu, f"{gpu:.0f}%")
        else:
            self._g_gpu.set_value(0, "N/A")
        disk = snap.get("disk", -1.0)
        if disk >= 0:
            self._g_disk.set_value(disk, f"{disk:.0f}%")
        else:
            self._g_disk.set_value(0, "N/A")
        try:
            root_path = Path(sys.executable).anchor or "/" if _OS == "Windows" else "/"
            du = psutil.disk_usage(root_path)
            used_gb = du.used / (1024 ** 3)
            tot_gb = du.total / (1024 ** 3)
            free_gb = du.free / (1024 ** 3)
            io_txt = f"{disk:.0f}%" if disk >= 0 else "N/A"
            self._g_disk.setToolTip(
                f"Live Disk Activity: {io_txt}\n"
                f"Drive {root_path}: {used_gb:.1f} / {tot_gb:.1f} GB used ({du.percent:.0f}% full, {free_gb:.1f} GB free)"
            )
        except Exception:
            pass

        self._net_panel.set_code(net_str)
        self._net_spark.push(net)
        if tmp >= 0:
            self._tmp_chip_lbl.setText(f"TMP  {tmp:.0f}°C")
            self._tmp_chip_lbl.setStyleSheet(
                f"color: {C.RED if tmp >= 85 else C.ACC}; background: {C.PANEL2}; border: 1px solid {C.BORDER}; border-radius: 6px; padding: 3px;")
        else:
            self._tmp_chip_lbl.setText("TMP  N/A")

        try:
            self.hud.set_readouts(cpu, mem, net_str)
        except Exception:
            pass

        try:
            elapsed = time.time() - psutil.boot_time()
            h, m = int(elapsed // 3600), int((elapsed % 3600) // 60)
            self._uptime_lbl.setText(f"UP {h:02d}:{m:02d}")
        except Exception:
            self._uptime_lbl.setText("UP --:--")
        try:
            self._proc_lbl.setText(f"PROC {len(psutil.pids())}")
        except Exception:
            self._proc_lbl.setText("PROC --")

    def _build_header(self) -> QWidget:
        w = QWidget()
        w.setFixedHeight(96)
        w.setStyleSheet(f"""
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 {C.PANEL}, stop:1 {C.DARK});
            border-bottom: 1px solid {C.BORDER_B};
        """)
        outer = QVBoxLayout(w)
        outer.setContentsMargins(14, 6, 14, 6)
        outer.setSpacing(6)

        try:
            _pdir = _resource_dir() / "plugins"
            self._pcount = sum(1 for _pf in _pdir.glob("*.py") if not _pf.name.startswith("_")) if _pdir.is_dir() else 30
        except Exception:
            self._pcount = 30
        try:
            from core.skill_engine import get_engine as _get_se
            _sk_total = _get_se().stats().get("total", 3780)
            self._sk_lbl = f"{_sk_total // 100 / 10:.1f}K+" if _sk_total >= 1000 else str(_sk_total)
        except Exception:
            self._sk_lbl = "3.7K+"

        _ui_font = "Segoe UI" if _OS == "Windows" else "Courier New"

        # ── Row 1: SI Identity, Quick Controls, Live State Capsule, Clock ───
        row1 = QHBoxLayout()
        row1.setSpacing(8)

        si_orb = QLabel("◈ SI")
        si_orb.setFixedHeight(26)
        si_orb.setFont(QFont("Consolas" if _OS == "Windows" else "Courier New", 8, QFont.Weight.Bold))
        si_orb.setStyleSheet(f"""
            color: {C.PRI}; background: {C.PRI_GHO};
            border: 1px solid {C.PRI}; border-radius: 13px; padding: 0 9px;
        """)
        row1.addWidget(si_orb)

        _disp = self._assistant_name.upper()
        title_box = QHBoxLayout()
        title_box.setSpacing(7)
        self._title_lbl = QLabel(_disp)
        self._title_lbl.setFont(QFont(_ui_font, 14, QFont.Weight.Bold))
        self._title_lbl.setStyleSheet(f"color: {C.WHITE}; background: transparent; letter-spacing: 2px;")
        title_box.addWidget(self._title_lbl)

        _sub_text = ("SUPER INTELLIGENCE" if _disp in ("SHAVIS", "S.H.A.V.I.S.") else "PERSONAL SI")
        self._sub_lbl = QLabel(_sub_text)
        self._sub_lbl.setFont(QFont("Consolas" if _OS == "Windows" else "Courier New", 7, QFont.Weight.Bold))
        self._sub_lbl.setStyleSheet(
            f"color: {C.PRI_DIM}; background: {C.PANEL2}; border: 1px solid {C.BORDER}; "
            f"border-radius: 6px; padding: 2px 7px;"
        )
        title_box.addWidget(self._sub_lbl)
        row1.addLayout(title_box)

        row1.addSpacing(8)

        self._drawer_btn = QPushButton("⚙  Controls")
        self._drawer_btn.setFixedHeight(28)
        self._drawer_btn.setFont(QFont(_ui_font, 8, QFont.Weight.Bold))
        self._drawer_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._drawer_btn.setToolTip("Settings, Voice, Wake Word & Audio Studio")
        self._drawer_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL2}; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 8px; padding: 0 10px;
            }}
            QPushButton:hover {{ color: {C.PRI}; border-color: {C.PRI_DIM}; background: {C.PRI_GHO}; }}
            QPushButton:checked {{ color: {C.WHITE}; border-color: {C.PRI}; background: {C.PRI_GHO}; }}
        """)
        self._drawer_btn.setCheckable(True)
        self._drawer_btn.clicked.connect(self._toggle_drawer)
        row1.addWidget(self._drawer_btn)

        _cmd_txt = "⚡ CMD+K" if _OS == "Darwin" else "⚡ CTRL+K"
        self._cmd_pal_btn = QPushButton(_cmd_txt)
        self._cmd_pal_btn.setFixedHeight(28)
        self._cmd_pal_btn.setFont(QFont(_ui_font, 8, QFont.Weight.Bold))
        self._cmd_pal_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cmd_pal_btn.setToolTip("Command Palette & Quick Launcher [Ctrl+K]")
        self._cmd_pal_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL2}; color: {C.PRI};
                border: 1px solid {C.BORDER_B}; border-radius: 8px; padding: 0 10px;
            }}
            QPushButton:hover {{
                background: {C.PRI_GHO}; color: {C.WHITE}; border-color: {C.PRI};
            }}
        """)
        self._cmd_pal_btn.clicked.connect(self._open_command_palette)
        row1.addWidget(self._cmd_pal_btn)

        self._skills_btn = QPushButton(f"🔥 SKILL STORE ({self._sk_lbl})")
        self._skills_btn.setFixedHeight(28)
        self._skills_btn.setFont(QFont(_ui_font, 8, QFont.Weight.Bold))
        self._skills_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._skills_btn.setToolTip("Viral & Famous GitHub Tools + 3,780+ Skills [Ctrl+Shift+S]")
        self._skills_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(16, 240, 160, 0.12); color: {C.GREEN};
                border: 1px solid {C.GREEN_D}; border-radius: 8px; padding: 0 11px;
            }}
            QPushButton:hover {{
                background: rgba(16, 240, 160, 0.24); color: {C.WHITE}; border-color: {C.GREEN};
            }}
        """)
        self._skills_btn.clicked.connect(self._open_skills_hub)
        row1.addWidget(self._skills_btn)

        self._theme_btn = QPushButton("🎨")
        self._theme_btn.setFixedSize(28, 28)
        self._theme_btn.setFont(QFont(_ui_font, 10))
        self._theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme_btn.setToolTip("Cycle SI Theme Palette [Ctrl+T]")
        self._theme_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL2}; color: {C.ACC2};
                border: 1px solid {C.BORDER}; border-radius: 8px;
            }}
            QPushButton:hover {{
                background: {C.PRI_GHO}; border-color: {C.ACC2};
            }}
        """)
        self._theme_btn.clicked.connect(self._cycle_theme)
        row1.addWidget(self._theme_btn)

        self._look_btn = QPushButton("◈  LOOK")
        self._look_btn.setFixedHeight(28)
        self._look_btn.setFont(QFont(_ui_font, 8, QFont.Weight.Bold))
        self._look_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._look_btn.setToolTip("Appearance & HUD Studio — Centerpiece, Grid/Hex/Stars, Motion, Glass & Modules")
        self._look_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL2}; color: {C.PRI};
                border: 1px solid {C.BORDER_B}; border-radius: 8px; padding: 0 10px;
            }}
            QPushButton:hover {{ background: {C.PRI_GHO}; color: {C.WHITE}; border-color: {C.PRI}; }}
        """)
        self._look_btn.clicked.connect(self._open_appearance)
        row1.addWidget(self._look_btn)

        row1.addStretch(1)

        # Interactive Header State Capsule (click to Wake / Sleep instantly)
        self._hdr_state_btn = QPushButton("○  SLEEPING · TAP TO WAKE")
        self._hdr_state_btn.setFixedHeight(28)
        self._hdr_state_btn.setFont(QFont(_ui_font, 8, QFont.Weight.Bold))
        self._hdr_state_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hdr_state_btn.setToolTip("Click to toggle Wake / Sleep state")
        self._hdr_state_btn.clicked.connect(self._tap_wake_manual)
        self._hdr_state_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL2}; color: {C.PRI};
                border: 1px solid {C.BORDER_B}; border-radius: 14px; padding: 0 13px;
            }}
            QPushButton:hover {{ background: {C.PRI_GHO}; color: {C.WHITE}; border-color: {C.PRI}; }}
        """)
        row1.addWidget(self._hdr_state_btn)
        row1.addSpacing(8)

        right_col = QVBoxLayout(); right_col.setSpacing(0)
        self._clock_lbl = QLabel("00:00:00")
        self._clock_lbl.setFont(QFont("Consolas" if _OS == "Windows" else "Courier New", 13, QFont.Weight.Bold))
        self._clock_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        self._clock_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        right_col.addWidget(self._clock_lbl)
        self._date_lbl = QLabel("")
        self._date_lbl.setFont(QFont(_ui_font, 7))
        self._date_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        self._date_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        right_col.addWidget(self._date_lbl)
        row1.addLayout(right_col)
        outer.addLayout(row1)

        # ── Row 2: Prominent Top Modes & Plugins Dock ────────────────────────
        dock = QFrame()
        dock.setFixedHeight(36)
        dock.setStyleSheet(f"""
            QFrame {{
                background: rgba(10, 24, 40, 175);
                border: 1px solid {C.BORDER};
                border-radius: 10px;
            }}
        """)
        dock_lay = QHBoxLayout(dock)
        dock_lay.setContentsMargins(6, 3, 6, 3)
        dock_lay.setSpacing(5)

        self._mode_pills: dict[str, QPushButton] = {}
        self._active_mode_key = "hud"

        def _add_mode(key: str, label: str, tip: str, cb):
            b = QPushButton(label)
            b.setFixedHeight(26)
            b.setFont(QFont(_ui_font, 8, QFont.Weight.Bold))
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            def _run():
                self._highlight_mode_pill(key)
                cb()
            b.clicked.connect(_run)
            dock_lay.addWidget(b)
            self._mode_pills[key] = b
            return b

        self._mode_hud_btn = _add_mode("hud", "◈ HUD: FACE", "Toggle 3D Avatar Face ↔ Holographic Reactor Core", self._toggle_hud_style)
        _add_mode("learning", "🧠 Smart Learning", "Open SI Smart Learning Studio (PDF + Hardware Scan + AI Tutor)", self._launch_smart_ui)
        _add_mode("whiteboard", "🎨 Whiteboard", "Open SI Interactive Whiteboard Canvas", self._launch_whiteboard_ui)
        _add_mode("focus", "⏱ Focus", "Launch Pomodoro Focus Sprint HUD", self._launch_focus_ui)
        _add_mode("notes", "📝 Notes", "Open SI Knowledge Notes Deck", self._launch_notes_ui)
        _add_mode("tasks", "📋 Tasks", "Open Mission Task Board", self._launch_tasks_ui)
        _add_mode("budget", "💰 Budget", "Open Expense & Budget Tracker", self._launch_budget_ui)
        _add_mode("jobs", "💼 Jobs", "Search Live Jobs, Internships & Remote Roles", self._prompt_job_hunter)
        _add_mode("leads", "📞 Leads", "Find Local Business Phones & WhatsApp Outreach", self._prompt_lead_finder)
        _add_mode("research", "🔬 Research", "Multi-Source Cited Deep Research Report", self._prompt_deep_research)
        dock_lay.addStretch(1)
        _add_mode("plugins", f"🧩 Plugins ({self._pcount})", "Manage & Toggle Installed SI Plugins", self._open_plugin_manager)
        self._highlight_mode_pill("hud")

        outer.addWidget(dock)
        return w
    def _highlight_mode_pill(self, active_key: str):
        self._active_mode_key = active_key
        for k, b in getattr(self, "_mode_pills", {}).items():
            on = (k == active_key)
            b.setStyleSheet(f"""
                QPushButton {{
                    background: {C.PRI_GHO if on else 'transparent'};
                    color: {C.WHITE if on else C.TEXT_MED};
                    border: 1px solid {C.PRI if on else 'transparent'};
                    border-radius: 7px;
                    padding: 0 9px;
                }}
                QPushButton:hover {{
                    background: {C.PRI_GHO};
                    color: {C.WHITE};
                    border-color: {C.BORDER_B};
                }}
            """)
    def _tick_clock(self):
        self._clock_lbl.setText(time.strftime("%H:%M:%S"))
        self._date_lbl.setText(time.strftime("%a %d %b %Y"))
    def _build_left_panel(self) -> QWidget:
        outer = QWidget()
        outer.setFixedWidth(_LEFT_W)
        outer.setStyleSheet(f"QWidget {{ background: rgba(5, 13, 22, 210); border-right: 1px solid {C.BORDER}; }}")
        outer_lay = QVBoxLayout(outer)
        outer_lay.setContentsMargins(6, 8, 6, 8)
        outer_lay.setSpacing(6)

        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setStyleSheet("QScrollArea { background: transparent; border: none; }" + scroll_css())
        sc.viewport().setStyleSheet("background: transparent;")

        inner = QWidget()
        inner.setStyleSheet("background: transparent; border: none;")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(2, 0, 4, 0)
        lay.setSpacing(8)
        _ui_font = "Segoe UI" if _OS == "Windows" else "Courier New"

        self._sys_panel = HoloPanel("SYSTEMS", "")
        self._sys_panel.set_side("left", 1)
        ggrid = QWidget()
        ggrid.setStyleSheet("background: transparent;")
        from PyQt6.QtWidgets import QGridLayout
        gl = QGridLayout(ggrid)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(4)
        self._g_cpu = RingGauge("CPU")
        self._g_mem = RingGauge("MEM")
        self._g_gpu = RingGauge("GPU")
        self._g_disk = RingGauge("DISK")
        for idx, g in enumerate((self._g_cpu, self._g_mem, self._g_gpu, self._g_disk)):
            g.setMinimumSize(68, 70)
            gl.addWidget(g, idx // 2, idx % 2)
        self._sys_panel.body.addWidget(ggrid)

        self._tmp_chip_lbl = QLabel("TMP  N/A")
        self._tmp_chip_lbl.setFont(px_font(10, QFont.Weight.DemiBold, mono=True))
        self._tmp_chip_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._tmp_chip_lbl.setStyleSheet(f"color: {C.ACC}; background: {C.PANEL2}; border: 1px solid {C.BORDER}; border-radius: 6px; padding: 3px;")
        self._sys_panel.body.addWidget(self._tmp_chip_lbl)

        info_panel = QWidget()
        info_panel.setFixedHeight(24)
        info_panel.setStyleSheet(f"background: {C.PANEL2}; border: 1px solid {C.BORDER}; border-radius: 6px;")
        ip_lay = QHBoxLayout(info_panel)
        ip_lay.setContentsMargins(6, 2, 6, 2)
        ip_lay.setSpacing(4)
        self._uptime_lbl = QLabel("UP --:--")
        self._uptime_lbl.setFont(px_font(9, QFont.Weight.Bold, mono=True))
        self._uptime_lbl.setStyleSheet(f"color: {C.GREEN}; background: transparent; border: none;")
        ip_lay.addWidget(self._uptime_lbl)
        ip_lay.addStretch()
        self._proc_lbl = QLabel("PROC --")
        self._proc_lbl.setFont(px_font(9, mono=True))
        self._proc_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
        ip_lay.addWidget(self._proc_lbl)
        ip_lay.addStretch()
        os_name = {"Windows": "WIN", "Darwin": "MAC", "Linux": "LNX"}.get(_OS, _OS.upper())
        os_lbl = QLabel(os_name)
        os_lbl.setFont(px_font(9, QFont.Weight.Bold, mono=True))
        os_lbl.setStyleSheet(f"color: {C.ACC2}; background: transparent; border: none;")
        ip_lay.addWidget(os_lbl)
        self._sys_panel.body.addWidget(info_panel)
        lay.addWidget(self._sys_panel)

        self._net_panel = HoloPanel("NETWORK", "--")
        self._net_panel.set_side("left", 2)
        self._net_spark = Sparkline(samples=50, floor=0.25)
        self._net_spark.setFixedHeight(42)
        self._net_panel.body.addWidget(self._net_spark)
        lay.addWidget(self._net_panel)

        self._apps_panel = HoloPanel("WINDOWS", "")
        self._apps_panel.set_side("left", 3)
        self._app_tiles = AppTiles()
        self._app_tiles.picked.connect(self._focus_app)
        self._apps_panel.body.addWidget(self._app_tiles)
        self._apps_panel.setVisible(_OS == "Windows")
        lay.addWidget(self._apps_panel)

        self._tasks_panel = HoloPanel("TASKS", "")
        self._tasks_panel.set_side("left", 4)
        self._tasks_tab = "tasks"
        self._task_tab_btns = {}
        tab_bar = QHBoxLayout()
        tab_bar.setContentsMargins(0, 0, 0, 2)
        tab_bar.setSpacing(4)
        for key, lbl_t in (("tasks", "TASKS"), ("routines", "ROUTINES")):
            tb = QPushButton(lbl_t)
            tb.setCheckable(True)
            tb.setChecked(key == "tasks")
            tb.setFixedHeight(20)
            tb.setCursor(Qt.CursorShape.PointingHandCursor)
            tb.setFont(px_font(8, QFont.Weight.DemiBold, spacing=0.8))
            tb.clicked.connect(lambda _=False, k=key: self._set_tasks_tab(k))
            tab_bar.addWidget(tb, 1)
            self._task_tab_btns[key] = tb
        self._tasks_panel.body.addLayout(tab_bar)
        self._tasks_stack = QStackedWidget()
        t_box = QWidget(); t_box.setStyleSheet("background: transparent;")
        t_lay = QVBoxLayout(t_box); t_lay.setContentsMargins(0, 0, 0, 0); t_lay.setSpacing(4)
        self._task_rows = []
        for _ in range(5):
            row = TaskRow()
            row.clicked.connect(self._open_task)
            row.hide()
            t_lay.addWidget(row)
            self._task_rows.append(row)
        self._tasks_empty = QLabel("No background tasks yet.")
        self._tasks_empty.setFont(px_font(9))
        self._tasks_empty.setWordWrap(True)
        self._tasks_empty.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        t_lay.addWidget(self._tasks_empty)

        r_box = QWidget(); r_box.setStyleSheet("background: transparent;")
        r_lay = QVBoxLayout(r_box); r_lay.setContentsMargins(0, 0, 0, 0); r_lay.setSpacing(4)
        self._routine_rows = []
        for _ in range(8):
            row = RoutineRow()
            row.clicked.connect(self._open_routine)
            row.toggled.connect(self._toggle_routine)
            row.hide()
            r_lay.addWidget(row)
            self._routine_rows.append(row)
        self._routines_empty = QLabel("Say 'every weekday at 08:30 tell me the weather' to add a routine.")
        self._routines_empty.setFont(px_font(9))
        self._routines_empty.setWordWrap(True)
        self._routines_empty.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        r_lay.addWidget(self._routines_empty)

        self._tasks_stack.addWidget(t_box)
        self._tasks_stack.addWidget(r_box)
        self._tasks_panel.body.addWidget(self._tasks_stack)
        lay.addWidget(self._tasks_panel)

        self._style_task_tabs()
        self._tasks_tmr = QTimer(self)
        self._tasks_tmr.timeout.connect(self._refresh_tasks)
        self._tasks_tmr.start(2200)
        if _OS == "Windows":
            self._apps_busy = False
            self._apps_tmr = QTimer(self)
            self._apps_tmr.timeout.connect(self._poll_apps)
            self._apps_tmr.start(2500)
            QTimer.singleShot(800, self._poll_apps)

        def _make_op_btn(title: str, tip: str, cb, accent: bool = False):
            btn = QPushButton(title)
            btn.setFixedHeight(29)
            btn.setFont(QFont(_ui_font, 8, QFont.Weight.Bold))
            btn.setToolTip(tip)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if accent:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: rgba(16, 240, 160, 0.10); color: {C.GREEN};
                        border: 1px solid {C.GREEN_D}; border-radius: 7px;
                        padding: 0 10px; text-align: left;
                    }}
                    QPushButton:hover {{ background: rgba(16, 240, 160, 0.22); color: {C.WHITE}; border-color: {C.GREEN}; }}
                """)
            else:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: {C.PANEL2}; color: {C.TEXT};
                        border: 1px solid {C.BORDER}; border-radius: 7px;
                        padding: 0 10px; text-align: left;
                    }}
                    QPushButton:hover {{ background: {C.PRI_GHO}; color: {C.WHITE}; border-color: {C.PRI}; }}
                """)
            btn.clicked.connect(cb)
            return btn

        self._left_store_btn = _make_op_btn(
            f"🔥 Viral && GitHub Store ({getattr(self, '_sk_lbl', '3.8K+')})",
            "Browse Famous GitHub Tools & 3,800+ Skills [Ctrl+Shift+S]",
            self._open_skills_hub, accent=True)
        lay.addWidget(self._left_store_btn)
        lay.addWidget(_make_op_btn("🎙  Audio && Mic Studio", "Mic Boost Slider, AGC, Noise Gate & Calibration", self._open_audio_devices))
        lay.addWidget(_make_op_btn("◈  Appearance && Look", "Switch 3D Face / Arc Core / Reactor & HUD Theme", self._open_appearance))
        lay.addWidget(_make_op_btn("📋  Smart Clipboard", "Open Floating Clipboard HUD", self._launch_clipboard_ui))
        lay.addWidget(_make_op_btn("🚀  Optimize PC", "Flush DNS & Trim Memory", lambda: self._execute_plugin_by_name("system_optimizer", {"action": "boost"})))
        lay.addWidget(_make_op_btn("🧠  Memory Vault", "Inspect & Manage Persistent SI Memory", self._open_memory_panel))
        lay.addStretch(1)

        sc.setWidget(inner)
        outer_lay.addWidget(sc, 1)

        badges_row = QHBoxLayout()
        badges_row.setSpacing(4)
        badges_row.setContentsMargins(0, 0, 0, 0)
        for txt, col, tip in [
            ("● CORE ON", C.GREEN, "SI Core Active"),
            ("● SEC OK", C.PRI, "Permissions & Lock Ready"),
            ("SI v2.2", C.TEXT_MED, f"Protocol {APP_PROTOCOL}"),
        ]:
            lbl = QLabel(txt)
            lbl.setFixedHeight(22)
            lbl.setFont(QFont("Consolas" if _OS == "Windows" else "Courier New", 7, QFont.Weight.Bold))
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setToolTip(tip)
            lbl.setStyleSheet(f"color: {col}; background: {C.PANEL2}; border: 1px solid {C.BORDER_A}; border-radius: 6px; padding: 2px;")
            badges_row.addWidget(lbl)
        outer_lay.addLayout(badges_row)
        return outer
    def _build_right_panel(self) -> QWidget:
        w = QWidget()
        w.setFixedWidth(_RIGHT_W)
        w.setStyleSheet(f"background: {C.DARK}; border-left: 1px solid {C.BORDER};")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(7)
        _ui_font = "Segoe UI" if _OS == "Windows" else "Courier New"
        def _sec(txt):
            l = QLabel(f"▸ {txt}")
            l.setFont(QFont(_ui_font, 8, QFont.Weight.Bold))
            l.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
            return l
        lay.addWidget(_sec("STREAM & ACTIVITY LOG"))
        self._log = LogWidget()
        lay.addWidget(self._log, stretch=1)
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        lay.addWidget(sep)
        lay.addWidget(_sec("CONTEXT / FILE DROP"))
        self._drop_zone = FileDropZone()
        self._drop_zone.file_selected.connect(self._on_file_selected)
        lay.addWidget(self._drop_zone)
        self._file_hint = QLabel("No file loaded — drop or click above to upload")
        self._file_hint.setFont(QFont(_ui_font, 8))
        self._file_hint.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        self._file_hint.setWordWrap(True)
        lay.addWidget(self._file_hint)
        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        lay.addWidget(sep2)
        lay.addWidget(_sec("COMMAND INPUT"))

        # Quick Action Prompt Chips
        chips_box = QWidget()
        chips_box.setStyleSheet("background: transparent;")
        chips_lay = QHBoxLayout(chips_box)
        chips_lay.setContentsMargins(0, 0, 0, 2)
        chips_lay.setSpacing(4)

        def _make_chip(txt, prompt):
            chip = QPushButton(txt)
            chip.setFixedHeight(23)
            chip.setFont(QFont(_ui_font, 7, QFont.Weight.Bold))
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setStyleSheet(f"""
                QPushButton {{
                    background: {C.PANEL2}; color: {C.TEXT_MED};
                    border: 1px solid {C.BORDER}; border-radius: 11px; padding: 0 7px;
                }}
                QPushButton:hover {{
                    background: {C.PRI_GHO}; color: {C.WHITE}; border-color: {C.PRI};
                }}
            """)
            chip.clicked.connect(lambda: self._quick_prompt(prompt))
            return chip

        chips_lay.addWidget(_make_chip("🚀 Boost", "Optimize PC"))
        chips_lay.addWidget(_make_chip("💼 Jobs", "Find remote software developer jobs"))
        chips_lay.addWidget(_make_chip("📞 Leads", "Find coffee shop phone numbers near Austin"))
        chips_lay.addWidget(_make_chip("⏱ Focus", "Start focus mode"))
        chips_lay.addWidget(_make_chip("📡 Ping", "Check ping"))
        chips_lay.addWidget(_make_chip("🔥 Viral", "Show top viral GitHub skills"))
        lay.addWidget(chips_box)

        lay.addLayout(self._build_input_row())
        self._interrupt_btn = QPushButton("✋  INTERRUPT  [ESC]")
        self._interrupt_btn.setFixedHeight(34)
        self._interrupt_btn.setFont(QFont(_ui_font, 8, QFont.Weight.Bold))
        self._interrupt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._interrupt_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(56, 8, 22, 160); color: {C.MUTED_C};
                border: 1px solid {C.MUTED_C}; border-radius: 8px;
            }}
            QPushButton:hover {{
                background: rgba(95, 14, 36, 210); color: #ffffff; border: 1px solid #ff6688;
            }}
            QPushButton:pressed {{
                background: #300018;
            }}
        """)
        self._interrupt_btn.clicked.connect(self._do_interrupt)
        lay.addWidget(self._interrupt_btn)
        mic_row = QHBoxLayout()
        mic_row.setSpacing(6)
        self._mute_btn = QPushButton("🎙  MICROPHONE ACTIVE")
        self._mute_btn.setFixedHeight(32)
        self._mute_btn.setFont(QFont(_ui_font, 8, QFont.Weight.Bold))
        self._mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mute_btn.clicked.connect(self._toggle_mute)
        self._style_mute_btn()
        mic_row.addWidget(self._mute_btn, 1)

        self._wake_quick_btn = QPushButton("👂  WAKE NOW")
        self._wake_quick_btn.setFixedHeight(32)
        self._wake_quick_btn.setFont(QFont(_ui_font, 8, QFont.Weight.Bold))
        self._wake_quick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._wake_quick_btn.clicked.connect(self._tap_wake_manual)
        mic_row.addWidget(self._wake_quick_btn)
        self._style_wake_quick_btn(awake=False, state="SLEEPING")
        lay.addLayout(mic_row)
        return w
    def _build_quick_drawer(self) -> QWidget:
        """Floating Controls panel grouped and sorted by daily usefulness."""
        _BTN_STYLE_PRI = f"""
            QPushButton {{
                background: #00091a; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 4px;
                text-align: left; padding: 0 8px;
            }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}
        """
        _BTN_STYLE_DIM = f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 4px;
                text-align: left; padding: 0 8px;
            }}
            QPushButton:hover {{ color: {C.PRI}; border-color: {C.BORDER_B}; }}
        """
        w = QWidget(self.centralWidget())
        w.setObjectName("QuickDrawer")
        w.setStyleSheet(f"""
            QWidget#QuickDrawer {{
                background: {C.DARK};
                border: 1px solid {C.BORDER_B};
                border-top: none;
                border-radius: 0 0 8px 8px;
            }}
        """)
        w.hide()
        outer_lay = QVBoxLayout(w)
        outer_lay.setContentsMargins(10, 8, 10, 10)
        outer_lay.setSpacing(6)

        hdr = QLabel("◈ CONTROLS  (MOST USED FIRST)")
        hdr.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.PRI_DIM}; background: transparent; "
                          f"border-bottom: 1px solid {C.BORDER}; padding-bottom: 4px;")
        outer_lay.addWidget(hdr)

        sc = QScrollArea(w)
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setStyleSheet(f"""
            QScrollArea {{ background: transparent; border: none; }}
            QScrollArea > QWidget > QWidget {{ background: transparent; }}
            QScrollBar:vertical {{ background: transparent; width: 5px; margin: 0; }}
            QScrollBar::handle:vertical {{ background: {C.BORDER_B}; border-radius: 2px; min-height: 20px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        """)
        body_w = QWidget()
        lay = QVBoxLayout(body_w)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(4)

        def _sec(title: str, first: bool = False):
            lbl = QLabel(title)
            lbl.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
            top_m = 2 if first else 7
            lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; margin-top: {top_m}px;")
            lay.addWidget(lbl)

        # ── 1. Voice, Mic & Wake (most-used daily controls) ────────────────────
        _sec("VOICE & AUDIO", first=True)
        audio_btn = QPushButton("🎙  AUDIO && MIC CALIBRATION")
        audio_btn.setFixedHeight(28)
        audio_btn.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        audio_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        audio_btn.setStyleSheet(_BTN_STYLE_PRI)
        audio_btn.clicked.connect(self._open_audio_devices)
        lay.addWidget(audio_btn)

        self._wake_btn = QPushButton()
        self._wake_btn.setFixedHeight(26)
        self._wake_btn.setFont(QFont("Courier New", 7))
        self._wake_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._wake_btn.clicked.connect(self._toggle_wake_word)
        lay.addWidget(self._wake_btn)

        self._wake_sleep_btn = QPushButton()
        self._wake_sleep_btn.setFixedHeight(26)
        self._wake_sleep_btn.setFont(QFont("Courier New", 7))
        self._wake_sleep_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._wake_sleep_btn.clicked.connect(self._tap_wake_manual)
        lay.addWidget(self._wake_sleep_btn)

        self._wake_cfg_btn = QPushButton("⚙  WAKE SETTINGS && TEST")
        self._wake_cfg_btn.setFixedHeight(26)
        self._wake_cfg_btn.setFont(QFont("Courier New", 7))
        self._wake_cfg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._wake_cfg_btn.setStyleSheet(_BTN_STYLE_DIM)
        self._wake_cfg_btn.clicked.connect(self._open_wake_config)
        lay.addWidget(self._wake_cfg_btn)

        self._wake_btn.setText("🎙  WAKE WORD")
        self._wake_btn.setStyleSheet(_BTN_STYLE_DIM)
        self._wake_sleep_btn.hide()

        self._ptt_btn = QPushButton()
        self._ptt_btn.setFixedHeight(26)
        self._ptt_btn.setFont(QFont("Courier New", 7))
        self._ptt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ptt_btn.clicked.connect(self._toggle_ptt)
        lay.addWidget(self._ptt_btn)
        self._refresh_talk_btns()

        # ── 2. Intelligence, Memory & Appearance ───────────────────────────────
        _sec("INTELLIGENCE & APPEARANCE")
        mem_btn = QPushButton("🧠  MEMORY VAULT")
        mem_btn.setFixedHeight(26)
        mem_btn.setFont(QFont("Courier New", 7))
        mem_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        mem_btn.setStyleSheet(_BTN_STYLE_DIM)
        mem_btn.clicked.connect(self._open_memory_panel)
        lay.addWidget(mem_btn)

        look_btn = QPushButton("◈  APPEARANCE && HUD")
        look_btn.setFixedHeight(26)
        look_btn.setFont(QFont("Courier New", 7))
        look_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        look_btn.setStyleSheet(_BTN_STYLE_PRI)
        look_btn.clicked.connect(lambda: (self._toggle_drawer(False), self._open_appearance()))
        lay.addWidget(look_btn)

        self._hud_btn = QPushButton()
        self._hud_btn.setFixedHeight(26)
        self._hud_btn.setFont(QFont("Courier New", 7))
        self._hud_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hud_btn.clicked.connect(self._toggle_hud_style)
        lay.addWidget(self._hud_btn)
        self._refresh_hud_btn()

        cust_btn = QPushButton("⚙  CUSTOMISE ASSISTANT")
        cust_btn.setFixedHeight(26)
        cust_btn.setFont(QFont("Courier New", 7))
        cust_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cust_btn.setStyleSheet(_BTN_STYLE_DIM)
        cust_btn.clicked.connect(self._open_customize)
        lay.addWidget(cust_btn)

        prov_btn = QPushButton("🤖  ENGINE && PROVIDERS")
        prov_btn.setFixedHeight(26)
        prov_btn.setFont(QFont("Courier New", 7))
        prov_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        prov_btn.setStyleSheet(_BTN_STYLE_DIM)
        prov_btn.clicked.connect(lambda: (self._toggle_drawer(False), self._open_providers()))
        lay.addWidget(prov_btn)

        pilot_btn = QPushButton("◈  DESKTOP PILOT")
        pilot_btn.setFixedHeight(26)
        pilot_btn.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        pilot_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        pilot_btn.setStyleSheet(_BTN_STYLE_PRI)
        pilot_btn.clicked.connect(lambda: (self._toggle_drawer(False), self._open_desktop_pilot()))
        lay.addWidget(pilot_btn)

        self._brief_btn = QPushButton()
        self._brief_btn.setFixedHeight(26)
        self._brief_btn.setFont(QFont("Courier New", 7))
        self._brief_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._brief_btn.clicked.connect(self._toggle_brief)
        lay.addWidget(self._brief_btn)

        # ── 3. Remote, Plugins & Display ───────────────────────────────────────
        _sec("REMOTE & PLUGINS")
        remote_btn = QPushButton("◉  REMOTE CONTROL")
        remote_btn.setFixedHeight(28)
        remote_btn.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        remote_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        remote_btn.setStyleSheet(_BTN_STYLE_PRI)
        remote_btn.clicked.connect(self._open_remote)
        lay.addWidget(remote_btn)

        plugin_btn = QPushButton("🧩  PLUGIN MANAGER")
        plugin_btn.setFixedHeight(26)
        plugin_btn.setFont(QFont("Courier New", 7))
        plugin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        plugin_btn.setStyleSheet(_BTN_STYLE_DIM)
        plugin_btn.clicked.connect(self._open_plugin_manager)
        lay.addWidget(plugin_btn)

        settings_btn = QPushButton("⚙  PLUGIN SETTINGS")
        settings_btn.setFixedHeight(26)
        settings_btn.setFont(QFont("Courier New", 7))
        settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        settings_btn.setStyleSheet(_BTN_STYLE_DIM)
        settings_btn.clicked.connect(self._open_plugin_settings)
        lay.addWidget(settings_btn)

        fs_btn = QPushButton("⛶  FULLSCREEN  [F11]")
        fs_btn.setFixedHeight(26)
        fs_btn.setFont(QFont("Courier New", 7))
        fs_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        fs_btn.setStyleSheet(_BTN_STYLE_DIM)
        fs_btn.clicked.connect(self._toggle_fullscreen)
        lay.addWidget(fs_btn)

        # ── 4. Security, Updates & System ──────────────────────────────────────
        _sec("SECURITY & SYSTEM")
        lock_btn = QPushButton("🔒  LOCK SHAVIS  [Ctrl+L]")
        lock_btn.setFixedHeight(26)
        lock_btn.setFont(QFont("Courier New", 7))
        lock_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        lock_btn.setStyleSheet(_BTN_STYLE_DIM)
        lock_btn.clicked.connect(lambda: (self._toggle_drawer(False), self._lock_now()))
        lay.addWidget(lock_btn)

        pin_btn = QPushButton("🔑  SET UNLOCK PIN")
        pin_btn.setFixedHeight(26)
        pin_btn.setFont(QFont("Courier New", 7))
        pin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        pin_btn.setStyleSheet(_BTN_STYLE_DIM)
        pin_btn.clicked.connect(lambda: (self._toggle_drawer(False), self._open_pin_dialog()))
        lay.addWidget(pin_btn)

        ota_btn = QPushButton("🔄  CHECK UPDATES (OTA)")
        ota_btn.setFixedHeight(26)
        ota_btn.setFont(QFont("Courier New", 7))
        ota_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ota_btn.setStyleSheet(_BTN_STYLE_PRI)
        ota_btn.clicked.connect(lambda: (self._toggle_drawer(False), self._check_ota_updates(manual=True)))
        lay.addWidget(ota_btn)

        self._ota_auto_btn = QPushButton()
        self._ota_auto_btn.setFixedHeight(26)
        self._ota_auto_btn.setFont(QFont("Courier New", 7))
        self._ota_auto_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ota_auto_btn.clicked.connect(self._toggle_ota_auto)
        lay.addWidget(self._ota_auto_btn)
        self._refresh_ota_auto_btn()

        self._autostart_btn = QPushButton("◉  AUTO-START: OFF")
        self._autostart_btn.setFixedHeight(26)
        self._autostart_btn.setFont(QFont("Courier New", 7))
        self._autostart_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._autostart_btn.clicked.connect(self._toggle_autostart)
        lay.addWidget(self._autostart_btn)
        self._update_autostart_btn(False)

        sc_btn = QPushButton("⊞  DESKTOP SHORTCUT")
        sc_btn.setFixedHeight(26)
        sc_btn.setFont(QFont("Courier New", 7))
        sc_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sc_btn.setStyleSheet(_BTN_STYLE_DIM)
        sc_btn.clicked.connect(self._create_desktop_shortcut)
        lay.addWidget(sc_btn)

        about_btn = QPushButton("ℹ  ABOUT && CREATOR")
        about_btn.setFixedHeight(26)
        about_btn.setFont(QFont("Courier New", 7))
        about_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        about_btn.setStyleSheet(_BTN_STYLE_DIM)
        about_btn.clicked.connect(lambda: (self._toggle_drawer(False), self._open_about()))
        lay.addWidget(about_btn)

        lay.addStretch(1)
        sc.setWidget(body_w)
        outer_lay.addWidget(sc, 1)
        self._drawer_scroll = sc
        self._drawer_body = body_w
        w.adjustSize()
        return w
    def _toggle_drawer(self, checked: bool):
        if checked:
            self._refresh_wake_btns()   # resolve wake state on open (lazy)
            self._refresh_ota_auto_btn()
            self._position_quick_drawer()
            self._quick_drawer.show()
            self._quick_drawer.raise_()
            self._animate_fade_in(self._quick_drawer, ms=170, slide_y=8)
        else:
            self._quick_drawer.hide()
    def _position_quick_drawer(self):
        if not hasattr(self, '_quick_drawer'):
            return
        _W = 246
        self._quick_drawer.setFixedWidth(_W)
        cw = self.centralWidget()
        max_h = max(320, (cw.height() if cw else 760) - 74)
        body_h = self._drawer_body.sizeHint().height() if hasattr(self, "_drawer_body") else 560
        target_h = min(max_h, body_h + 44)
        self._quick_drawer.setGeometry(14, 52, _W, target_h)
    def _build_input_row(self) -> QHBoxLayout:
        row = QHBoxLayout(); row.setSpacing(6)
        _ui_font = "Segoe UI" if _OS == "Windows" else "Courier New"
        self._input = QLineEdit()
        self._input.setPlaceholderText("Ask SHAVIS SI anything or install a skill…")
        self._input.setFont(QFont(_ui_font, 9))
        self._input.setFixedHeight(34)
        self._input.setStyleSheet(f"""
            QLineEdit {{
                background: {C.BG}; color: {C.WHITE};
                border: 1px solid {C.BORDER_B}; border-radius: 9px; padding: 4px 11px;
            }}
            QLineEdit:focus {{ border: 1px solid {C.PRI}; background: {C.PANEL}; }}
        """)
        self._input.returnPressed.connect(self._send)
        row.addWidget(self._input)
        send = QPushButton("▸")
        send.setFixedSize(34, 34)
        send.setFont(QFont(_ui_font, 11, QFont.Weight.Bold))
        send.setCursor(Qt.CursorShape.PointingHandCursor)
        send.setStyleSheet(f"""
            QPushButton {{
                background: {C.PRI_GHO}; color: {C.PRI};
                border: 1px solid {C.PRI}; border-radius: 9px;
            }}
            QPushButton:hover {{ background: {C.PRI}; color: {C.BG}; }}
        """)
        send.clicked.connect(self._send)
        row.addWidget(send)
        return row
    def _build_content_panel(self) -> QWidget:
        """
        Collapsible panel below the HUD — shows search results, news, briefings.
        Hidden by default; appears when show_content() is called.
        """
        w = QWidget()
        w.setObjectName("ContentPanel")
        w.setStyleSheet(f"""
            QWidget#ContentPanel {{
                background: {C.PANEL};
                border-top: 1px solid {C.BORDER_B};
            }}
        """)
        w.hide()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 7, 12, 8)
        lay.setSpacing(5)
        # ── header row ───────────────────────────────────────────────────────
        hdr = QHBoxLayout(); hdr.setSpacing(6)
        dot = QLabel("◈")
        dot.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        dot.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        hdr.addWidget(dot)
        self._content_title_lbl = QLabel("BRIEFING")
        self._content_title_lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        self._content_title_lbl.setStyleSheet(
            f"color: {C.PRI}; background: transparent; letter-spacing: 1px;"
        )
        hdr.addWidget(self._content_title_lbl)
        hdr.addStretch()
        self._content_ts_lbl = QLabel("")
        self._content_ts_lbl.setFont(QFont("Courier New", 7))
        self._content_ts_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        hdr.addWidget(self._content_ts_lbl)
        dismiss = QPushButton("DISMISS  ✕")
        dismiss.setFont(QFont("Courier New", 7))
        dismiss.setFixedHeight(18)
        dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        dismiss.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_DIM};
                border: 1px solid {C.BORDER}; border-radius: 2px; padding: 0 5px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        dismiss.clicked.connect(w.hide)
        hdr.addWidget(dismiss)
        lay.addLayout(hdr)
        # ── separator ─────────────────────────────────────────────────────────
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER};"); lay.addWidget(sep)
        # ── text display ──────────────────────────────────────────────────────
        self._content_display = QTextEdit()
        self._content_display.setReadOnly(True)
        self._content_display.setFont(QFont("Courier New", 8))
        self._content_display.setMinimumHeight(60)
        self._content_display.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._content_display.setStyleSheet(f"""
            QTextEdit {{
                background: {C.DARK};
                color: {C.TEXT};
                border: 1px solid {C.BORDER};
                border-radius: 3px;
                padding: 6px 8px;
                selection-background-color: {C.PRI_GHO};
            }}
            QScrollBar:vertical {{
                background: {C.BG}; width: 6px; border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {C.BORDER_B}; border-radius: 3px; min-height: 16px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0; border: none;
            }}
        """)
        lay.addWidget(self._content_display)
        return w
    def _show_content(self, title: str, text: str):
        """Slot — runs on Qt main thread. Updates and shows the content panel."""
        import time as _time
        # The panel opens below the head, so the head looks down at it. It is a
        # tiny thing that answers "did that land?" before you read a word.
        self.hud.glance(0.0, -0.85, hold=1.3)
        self._content_title_lbl.setText(title.upper()[:48])
        self._content_ts_lbl.setText(_time.strftime("%H:%M:%S"))
        self._content_display.setPlainText(text)
        self._content_display.moveCursor(
            self._content_display.textCursor().MoveOperation.Start
        )
        first_show = not self._content_panel.isVisible()
        self._content_panel.show()
        if first_show:
            total = self._center_split.height()
            self._center_split.setSizes([max(total - 220, 120), 220])
    # ── document review ──────────────────────────────────────────────────────
    # Rendered as rich text into the content panel that already exists, rather
    # than into a panel of its own. A review is read, not clicked, so QTextEdit
    # gives scrolling, selection and copy for nothing, and the HUD gains no
    # widget it has to lay out. Severity decides colour and order here because
    # that is presentation; the plugin supplies no styling and knows no palette,
    # which is also what lets a re-theme repaint a review correctly.
    # Severity is marked by a symbol and a colour, not by a word. The findings
    # themselves are in the user's language, and "[SERIOUS]" sitting inside a
    # Turkish sentence is the kind of seam this project tries not to have —
    # while translating the tag would mean a table per language, which is worse.
    # A shape carries it in every language, and shape plus colour still reads
    # for someone who cannot separate red from amber. What the marks mean
    # arrives the way everything else does: SHAVIS says it out loud.
    _REVIEW_MARKS = {"serious": ("RED", "▲"), "caution": ("ACC2", "●"), "note": ("PRI_DIM", "·")}
    @staticmethod
    def _esc(s) -> str:
        return (str(s or "").replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace("\n", "<br>"))
    def _show_review(self, title: str, summary: str, findings, unclear):
        """Slot — Qt main thread. Lays a document review into the content panel."""
        e = self._esc
        parts = [f'<div style="color:{C.TEXT}; font-family:Courier New;">']
        if summary:
            parts.append(
                f'<div style="color:{C.WHITE}; border-left:2px solid {C.PRI};'
                f' padding-left:8px; margin-bottom:10px;">{e(summary)}</div>')
        for f in (findings or []):
            key, shavis = self._REVIEW_MARKS.get(f.get("severity"), ("PRI_DIM", "·"))
            colour = getattr(C, key)
            parts.append(f'<div style="margin-bottom:11px;">')
            parts.append(
                f'<span style="color:{colour}; font-weight:bold;">{shavis}</span> '
                f'<span style="color:{C.WHITE}; font-weight:bold;">'
                f'{e(f.get("heading"))}</span>')
            if f.get("detail"):
                parts.append(f'<div style="margin-left:12px;">{e(f["detail"])}</div>')
            if f.get("quote"):
                # The document's own wording, visually separated from the
                # explanation so the two are never mistaken for each other.
                parts.append(
                    f'<div style="margin-left:12px; color:{C.TEXT_DIM};'
                    f' border-left:1px solid {C.BORDER}; padding-left:7px;">'
                    f'&ldquo;{e(f["quote"])}&rdquo;</div>')
            if f.get("suggestion"):
                parts.append(
                    f'<div style="margin-left:12px; color:{C.PRI};">'
                    f'&rarr; {e(f["suggestion"])}</div>')
            parts.append('</div>')
        if unclear:
            parts.append(
                f'<div style="margin-top:6px; border-top:1px solid {C.BORDER};'
                f' padding-top:7px; color:{C.TEXT_MED};">'
                'The document does not settle:</div>')
            for u in unclear:
                parts.append(
                    f'<div style="margin-left:12px; color:{C.TEXT_MED};">'
                    f'&middot; {e(u)}</div>')
        parts.append('</div>')
        import time as _time
        self.hud.glance(0.0, -0.85, hold=1.3)
        # Left as written, not upper-cased. The other content-panel titles are
        # the app's own English labels, but this one is the document's name in
        # the user's language, and str.upper() applies English casing rules to
        # it: Turkish "Sözleşmesi" comes back "SÖZLEŞMESI", having lost the
        # dotted capital İ. Python has no locale-aware upper to reach for, and
        # imposing one language's rules on all of them is the bug, not the fix.
        self._content_title_lbl.setText((title or "Document")[:48])
        self._content_ts_lbl.setText(_time.strftime("%H:%M:%S"))
        self._content_display.setHtml("".join(parts))
        self._content_display.moveCursor(
            self._content_display.textCursor().MoveOperation.Start)
        first_show = not self._content_panel.isVisible()
        self._content_panel.show()
        if first_show:
            total = self._center_split.height()
            self._center_split.setSizes([max(total - 260, 120), 260, 0])
    # ── quiz panel ───────────────────────────────────────────────────────────
    # An interactive twin of the content panel. The plugin only ever hands over
    # questions; everything about asking, marking and reporting happens here,
    # and the finished result is pushed back into the conversation the same way
    # a dropped file is — as a message SHAVIS reads and responds to. That keeps
    # the tool call short (it returns the moment the board is up) and leaves the
    # talking to the assistant, in the user's own language.
    def _quiz_btn(self, text: str, primary: bool = False) -> QPushButton:
        b = QPushButton(text)
        b.setFont(QFont("Courier New", 8))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setMinimumHeight(24)
        edge = C.BORDER_B if primary else C.BORDER
        col = C.PRI if primary else C.TEXT_MED
        b.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL2}; color: {col};
                border: 1px solid {edge}; border-radius: 2px;
                padding: 3px 9px; text-align: left;
            }}
            QPushButton:hover {{ color: {C.WHITE}; border-color: {C.PRI_DIM}; }}
            QPushButton:disabled {{ color: {C.TEXT_DIM}; border-color: {C.BORDER}; }}
        """)
        return b
    def _build_quiz_panel(self) -> QWidget:
        w = QWidget()
        w.setObjectName("QuizPanel")
        w.setStyleSheet(f"""
            QWidget#QuizPanel {{
                background: {C.PANEL};
                border-top: 1px solid {C.BORDER_B};
            }}
        """)
        w.hide()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 7, 12, 8)
        lay.setSpacing(6)
        hdr = QHBoxLayout(); hdr.setSpacing(6)
        dot = QLabel("◈")
        dot.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        dot.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        hdr.addWidget(dot)
        self._quiz_title_lbl = QLabel("QUIZ")
        self._quiz_title_lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        self._quiz_title_lbl.setStyleSheet(
            f"color: {C.PRI}; background: transparent; letter-spacing: 1px;")
        hdr.addWidget(self._quiz_title_lbl)
        hdr.addStretch()
        self._quiz_count_lbl = QLabel("")
        self._quiz_count_lbl.setFont(QFont("Courier New", 7))
        self._quiz_count_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        hdr.addWidget(self._quiz_count_lbl)
        quit_btn = QPushButton("DISMISS  ✕")
        quit_btn.setFont(QFont("Courier New", 7))
        quit_btn.setFixedHeight(18)
        quit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        quit_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_DIM};
                border: 1px solid {C.BORDER}; border-radius: 2px; padding: 0 5px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        quit_btn.clicked.connect(self._hide_quiz)
        hdr.addWidget(quit_btn)
        lay.addLayout(hdr)
        rule = QFrame(); rule.setFixedHeight(1)
        rule.setStyleSheet(f"background: {C.BORDER};")
        lay.addWidget(rule)
        self._quiz_q_lbl = QLabel("")
        self._quiz_q_lbl.setWordWrap(True)
        self._quiz_q_lbl.setFont(QFont("Courier New", 9))
        self._quiz_q_lbl.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        lay.addWidget(self._quiz_q_lbl)
        self._quiz_answers = QWidget()
        self._quiz_answers.setStyleSheet("background: transparent;")
        self._quiz_answers_lay = QVBoxLayout(self._quiz_answers)
        self._quiz_answers_lay.setContentsMargins(0, 2, 0, 0)
        self._quiz_answers_lay.setSpacing(4)
        lay.addWidget(self._quiz_answers)
        self._quiz_note_lbl = QLabel("")
        self._quiz_note_lbl.setWordWrap(True)
        self._quiz_note_lbl.setFont(QFont("Courier New", 8))
        self._quiz_note_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        self._quiz_note_lbl.hide()
        lay.addWidget(self._quiz_note_lbl)
        foot = QHBoxLayout()
        foot.addStretch()
        self._quiz_next_btn = self._quiz_btn("NEXT  →", primary=True)
        self._quiz_next_btn.setFixedWidth(110)
        self._quiz_next_btn.clicked.connect(self._quiz_next)
        self._quiz_next_btn.hide()
        foot.addWidget(self._quiz_next_btn)
        lay.addLayout(foot)
        self._quiz = None
        return w
    def _show_quiz(self, topic: str, questions, grader=None):
        """Slot — Qt main thread. Puts a fresh quiz on the board."""
        if not questions:
            return
        self._quiz = {
            "topic": topic or "",
            "questions": list(questions),
            "grader": grader,
            "i": 0,
            "results": [],
            "answered": False,
        }
        self._quiz_title_lbl.setText((topic or "quiz").upper()[:48])
        self.hud.glance(0.0, -0.85, hold=1.3)
        first_show = not self._quiz_panel.isVisible()
        self._quiz_panel.show()
        if first_show:
            total = self._center_split.height()
            self._center_split.setSizes([max(total - 250, 120), 0, 250])
        self._quiz_render()
    def _hide_quiz(self):
        self._quiz = None
        self._quiz_panel.hide()
    def _quiz_clear_answers(self):
        while self._quiz_answers_lay.count():
            item = self._quiz_answers_lay.takeAt(0)
            child = item.widget()
            if child is not None:
                child.setParent(None)
                child.deleteLater()
    def _quiz_render(self):
        q = self._quiz["questions"][self._quiz["i"]]
        n, total = self._quiz["i"] + 1, len(self._quiz["questions"])
        self._quiz_count_lbl.setText(f"{n} / {total}")
        self._quiz_q_lbl.setText(q.get("question", ""))
        self._quiz_note_lbl.hide()
        self._quiz_next_btn.hide()
        self._quiz["answered"] = False
        self._quiz_clear_answers()
        opts = q.get("options") or []
        if opts:
            for text in opts:
                b = self._quiz_btn("   " + text)
                b.clicked.connect(lambda _=False, t=text: self._quiz_submit(t))
                self._quiz_answers_lay.addWidget(b)
        else:
            row = QWidget(); row.setStyleSheet("background: transparent;")
            h = QHBoxLayout(row); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(6)
            field = QLineEdit()
            field.setFont(QFont("Courier New", 9))
            field.setPlaceholderText("your answer")
            field.setStyleSheet(f"""
                QLineEdit {{
                    background: {C.PANEL2}; color: {C.WHITE};
                    border: 1px solid {C.BORDER}; border-radius: 2px; padding: 4px 7px;
                }}
                QLineEdit:focus {{ border-color: {C.PRI_DIM}; }}
            """)
            send = self._quiz_btn("ANSWER", primary=True)
            send.setFixedWidth(90)
            field.returnPressed.connect(lambda: self._quiz_submit(field.text()))
            send.clicked.connect(lambda: self._quiz_submit(field.text()))
            h.addWidget(field, stretch=1)
            h.addWidget(send)
            self._quiz_answers_lay.addWidget(row)
            field.setFocus()
    def _quiz_submit(self, given: str):
        if self._quiz is None or self._quiz["answered"]:
            return
        self._quiz["answered"] = True
        q = self._quiz["questions"][self._quiz["i"]]
        grader = self._quiz.get("grader")
        verdict = None
        if callable(grader):
            try:
                verdict = grader(q, given)
            except Exception:
                verdict = None
        self._quiz["results"].append({
            "question": q.get("question", ""),
            "type": q.get("type", ""),
            "given": str(given or "").strip(),
            "answer": q.get("answer", ""),
            "correct": verdict,
        })
        for i in range(self._quiz_answers_lay.count()):
            wdg = self._quiz_answers_lay.itemAt(i).widget()
            if wdg is not None:
                wdg.setEnabled(False)
        if verdict is True:
            shavis, colour = "✓  correct", C.GREEN
        elif verdict is False:
            shavis, colour = "✕  " + str(q.get("answer", "")), C.RED
        else:
            # Open answers and near-miss gap-fills are SHAVIS's to judge. Saying
            # so is honest; marking it wrong here would be a guess.
            shavis, colour = "…  noted — I'll go over this one with you", C.ACC2
        note = q.get("note") or ""
        self._quiz_note_lbl.setText(shavis + (("\n" + note) if note else ""))
        self._quiz_note_lbl.setStyleSheet(f"color: {colour}; background: transparent;")
        self._quiz_note_lbl.show()
        last = self._quiz["i"] >= len(self._quiz["questions"]) - 1
        self._quiz_next_btn.setText("FINISH  →" if last else "NEXT  →")
        self._quiz_next_btn.show()
        self._quiz_next_btn.setFocus()
    def _quiz_next(self):
        if self._quiz is None:
            return
        if self._quiz["i"] >= len(self._quiz["questions"]) - 1:
            self._quiz_finish()
        else:
            self._quiz["i"] += 1
            self._quiz_render()
    def _quiz_finish(self):
        if self._quiz is None:
            return
        topic = self._quiz["topic"]
        results = self._quiz["results"]
        right = sum(1 for r in results if r["correct"] is True)
        unsure = sum(1 for r in results if r["correct"] is None)
        total = len(results)
        self._quiz_panel.hide()
        self._quiz = None
        self._log.append_log(f"QUIZ: {topic or 'quiz'} — {right}/{total} correct")
        # Hand it back to SHAVIS as a message, not as a tool return: the tool
        # call ended minutes ago. This is the same channel a dropped file uses.
        lines = [f"[QUIZ_DONE] topic={topic or 'general'} | "
                 f"auto-marked {right}/{total} correct"
                 + (f", {unsure} still need your marking" if unsure else "")]
        for i, r in enumerate(results, 1):
            state = ("correct" if r["correct"] is True
                     else "wrong" if r["correct"] is False else "NEEDS MARKING")
            lines.append(
                f"{i}. [{r['type']}] {r['question']} | they answered: "
                f"{r['given'] or '(blank)'} | expected: {r['answer']} | {state}")
        lines.append(
            "SHAVIS every question flagged NEEDS MARKING yourself — accept an answer "
            "that means the same thing. Then tell them how they did in their own "
            "language: the score, what they got wrong and why, in a couple of "
            "sentences. Offer another round only if it fits. "
            "Remember something only if it would still matter next week — that they "
            "are working through a subject, or keep missing the same thing. A score "
            "from one session is not worth a memory, and a memory per quiz would "
            "bury the things that are.")
        msg = "\n".join(lines)
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()
    def _build_footer(self) -> QWidget:
        w = QWidget()
        w.setFixedHeight(24)
        w.setStyleSheet(f"background: {C.DARK}; border-top: 1px solid {C.BORDER};")
        lay = QHBoxLayout(w); lay.setContentsMargins(14, 0, 14, 0)
        _ui_font = "Segoe UI" if _OS == "Windows" else "Courier New"
        def _fl(txt, color=C.TEXT_MED):
            l = QLabel(txt); l.setFont(QFont(_ui_font, 7))
            l.setStyleSheet(f"color: {color}; background: transparent;")
            return l
        lay.addWidget(_fl("[Ctrl+K] Command · [Ctrl+Shift+S] Store · [Ctrl+T] Theme · [Ctrl+L] Lock · [F4] Mute · [F11] Fullscreen"))
        lay.addStretch()
        credit_btn = QPushButton("SHAVIS SI  ·  SUPER INTELLIGENCE  ·  Made by Shazeb Anwar Khan  ·  ⓘ About")
        credit_btn.setFont(QFont(_ui_font, 7))
        credit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        credit_btn.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.PRI_DIM}; border: none; padding: 0; }}
            QPushButton:hover {{ color: {C.PRI}; }}
        """)
        credit_btn.clicked.connect(self._open_about)
        lay.addWidget(credit_btn)
        return w
    def _set_accent(self, hx: str) -> None:
        self._preview_ui_color(hx)
        try:
            from memory.config_manager import update_config
            update_config(ui_color=hx.strip().lower())
        except Exception as e:
            self._log.append_log(f"ERR: Colour not saved — {e}")
        self._on_look_changed("accent")

    def _open_appearance(self) -> None:
        if getattr(self, "_appearance_overlay", None) is not None:
            try:
                self._appearance_overlay.hide()
                self._appearance_overlay.deleteLater()
            except RuntimeError:
                pass
        cfg = _read_full_config()
        ov = AppearanceOverlay(self.hud.hud_style, cfg.get("ui_color", "") or DEFAULT_UI_COLOR,
                               parent=self.centralWidget())
        FrameDecor(ov)
        ov.centre_picked.connect(self._set_hud_style)
        ov.accent_picked.connect(self._set_accent)
        ov.custom_colour.connect(self._open_customize)
        ov.closed.connect(lambda o=ov: self._appearance_closed(o))
        self._appearance_overlay = ov
        self._centre_overlay(ov)

    def _appearance_closed(self, ov) -> None:
        self._appearance_overlay = None
        try:
            again = bool(ov.property("reopen"))
        except RuntimeError:
            again = False
        if again:
            QTimer.singleShot(0, self._open_appearance)

    def _open_providers(self) -> None:
        if getattr(self, "_providers_overlay", None) is not None:
            try:
                self._providers_overlay.hide()
                self._providers_overlay.deleteLater()
            except RuntimeError:
                pass
        ov = ProvidersOverlay(parent=self.centralWidget())
        FrameDecor(ov)
        if hasattr(ov, "closed"):
            ov.closed.connect(lambda: setattr(self, "_providers_overlay", None))
        if hasattr(ov, "saved"):
            ov.saved.connect(lambda: self._log.append_log("SYS: Engine & provider settings saved."))
        self._providers_overlay = ov
        self._centre_overlay(ov)

    def _open_pin_dialog(self) -> None:
        from core import inputlock
        cur = ""
        if inputlock.has_pin():
            c_txt, ok = QInputDialog.getText(self, "Unlock PIN", "Enter current PIN:", QLineEdit.EchoMode.Password)
            if not ok:
                return
            cur = c_txt
        pin1, ok = QInputDialog.getText(self, "Set Unlock PIN", "Enter new Unlock PIN (4+ chars):", QLineEdit.EchoMode.Password)
        if not ok:
            return
        prob = inputlock.pin_problem(pin1)
        if prob:
            self.show_toast("Unlock PIN", f"Invalid PIN: {prob}")
            return
        if inputlock.set_pin(pin1, current=cur):
            self.show_toast("Security", "Unlock PIN saved securely (PBKDF2).")
            self._log.append_log("SEC: Unlock PIN updated.")
        else:
            self.show_toast("Security", "Current PIN did not match.")

    def _lock_now(self) -> None:
        from core import inputlock
        if not inputlock.has_pin():
            self._open_pin_dialog()
            if not inputlock.has_pin():
                return
        inputlock.hold(
            "user",
            title="SHAVIS LOCKED",
            line="Enter your unlock PIN to resume access.",
            fallback=True,
        )

    def _modules(self):
        out = []
        for key, name in (("systems", "_sys_panel"), ("network", "_net_panel"),
                          ("windows", "_apps_panel"), ("tasks", "_tasks_panel")):
            if hasattr(self, name):
                out.append((key, getattr(self, name), "left"))
        return out

    def _update_connectors(self) -> None:
        try:
            root = self.centralWidget()
            if not isinstance(root, HudRoot):
                return
            hud = self.hud
            showing = (LOOK.hud and hud.isVisible()
                       and self._hud_cam_stack.currentWidget() is hud)
            if not showing:
                root.set_geometry_hints([], None)
                hud.set_connectors([])
                return
            gx, gy, r = hud.core_geometry()
            off = hud.mapTo(root, QPoint(0, 0))
            cx, cy = gx + off.x(), gy + off.y()
            R = r * (1.18 if hud.hud_style == "deck" else 1.05)
            lines = []
            for _key, panel, side in self._modules():
                if not panel.isVisible() or panel.height() < 36:
                    continue
                n = panel.node_point()
                q = panel.mapTo(root, QPoint(int(n.x()), int(n.y())))
                lines.append(connector(QPointF(q), -1 if side == "left" else 1, cx, cy, R))
            root.set_geometry_hints(lines, (cx, cy, r))
            hud.set_connectors([[QPointF(pt.x() - off.x(), pt.y() - off.y()) for pt in l] for l in lines])
        except Exception:
            pass

    def _start_boot(self) -> None:
        try:
            self.hud.start_boot()
            i = 0
            for _key, panel, _side in self._modules():
                if panel.isVisible():
                    panel.start_reveal(160 + i * 110)
                    i += 1
        except Exception:
            pass

    def _on_look_changed(self, key: str) -> None:
        for k, panel, _side in self._modules():
            if k:
                vis = LOOK.module_on(k) and (k != "windows" or _OS == "Windows")
                panel.setVisible(vis)
        root = self.centralWidget()
        root.update()
        for w in root.findChildren(QWidget):
            w.update()
        QTimer.singleShot(0, self._update_connectors)

    def _poll_apps(self) -> None:
        if getattr(self, "_apps_busy", False) or not hasattr(self, "_apps_panel"):
            return
        if not self._apps_panel.isVisible():
            return
        self._apps_busy = True
        def _work():
            try:
                from core import appidentity, screenview
                own = appidentity.own_pids()
                rows = [r for r in screenview.taskbar_windows() if r.get("pid") not in own]
                seen, apps = set(), []
                for r in rows:
                    prod = str(r.get("product") or "")
                    proc = str(r.get("process") or "").removesuffix(".exe").removesuffix(".EXE")
                    name = (proc if (not prod or "operating system" in prod.lower()) else prod) or proc
                    if name and name.lower() not in seen:
                        seen.add(name.lower())
                        apps.append((name, bool(r.get("minimized"))))
                self._apps_sig.emit(apps[:6])
            except Exception:
                self._apps_sig.emit([])
            finally:
                self._apps_busy = False
        threading.Thread(target=_work, daemon=True, name="hud-apps").start()

    def _on_apps(self, apps: list) -> None:
        if hasattr(self, "_app_tiles"):
            self._app_tiles.set_apps(apps)

    def _focus_app(self, name: str) -> None:
        def _work():
            try:
                from actions.window_control import window_control
                window_control({"action": "focus", "app": name}, player=None)
            except Exception as e:
                print(f"[Windows] focus failed: {e}")
        threading.Thread(target=_work, daemon=True).start()

    def _style_task_tabs(self) -> None:
        for k, b in self._task_tab_btns.items():
            on = (k == self._tasks_tab)
            b.setChecked(on)
            b.setStyleSheet(f"QPushButton {{ color: {C.PRI if on else C.TEXT_DIM}; background: {C.PRI_GHO if on else 'transparent'};"
                            f" border: 1px solid {C.PRI_DIM if on else C.BORDER}; border-radius: 4px; padding: 0 5px; }}"
                            f"QPushButton:hover {{ color: {C.WHITE}; }}")

    def _set_tasks_tab(self, key: str) -> None:
        self._tasks_tab = key
        self._tasks_stack.setCurrentIndex(0 if key == "tasks" else 1)
        self._tasks_panel.set_title("TASKS" if key == "tasks" else "ROUTINES")
        self._style_task_tabs()
        self._refresh_tasks()

    def _refresh_tasks(self) -> None:
        try:
            if not hasattr(self, "_tasks_panel") or not self._tasks_panel.isVisible():
                return
            if self._tasks_tab == "tasks":
                from core.tasks import desktop as _td
                eng = _td.engine()
                items = eng.list(5) if eng else []
                for idx, row in enumerate(self._task_rows):
                    if idx < len(items):
                        row.set_task(items[idx]); row.show()
                    else:
                        row.set_task(None); row.hide()
                self._tasks_empty.setVisible(not items)
                running = sum(1 for t in items if t.get("status") == "running")
                self._tasks_panel.set_code(f"{running} RUN" if running else (f"{len(items)}" if items else ""))
            else:
                from core.routines import desktop as _rd
                eng = _rd.engine()
                items = eng.list() if eng else []
                for idx, row in enumerate(self._routine_rows):
                    if idx < len(items):
                        r = dict(items[idx])
                        r["_when"] = eng.describe(items[idx])
                        row.set_routine(r); row.show()
                    else:
                        row.set_routine(None); row.hide()
                self._routines_empty.setVisible(not items)
                on_n = sum(1 for r in items if r.get("enabled"))
                self._tasks_panel.set_code(f"{on_n} ON" if items else "")
        except Exception:
            pass

    def _open_task(self, tid: str) -> None:
        try:
            from core.tasks import desktop as _td
            eng = _td.engine()
            t = eng.get(tid) if eng else None
            if not t:
                return
            body = t.get("result") or t.get("error") or "\n".join(e.get("text", "") for e in (t.get("events") or [])[-12:])
            self._show_content(f"TASK — {t.get('title', tid)[:36]}", body or f"Status: {t.get('status')}")
        except Exception:
            pass

    def _open_routine(self, rid: str) -> None:
        try:
            from core.routines import desktop as _rd
            eng = _rd.engine()
            r = next((x for x in (eng.list() if eng else []) if x.get("id") == rid), None)
            if r:
                self._show_content(f"ROUTINE — {r.get('name', rid)[:32]}",
                                   f"Schedule: {eng.describe(r)}\nKind: {r.get('kind')}\nEnabled: {r.get('enabled')}\nPrompt/Text: {r.get('text', '')}")
        except Exception:
            pass

    def _toggle_routine(self, rid: str, enabled: bool) -> None:
        try:
            from core.routines import desktop as _rd
            eng = _rd.engine()
            if eng:
                eng.update(rid, enabled=bool(enabled))
                self._refresh_tasks()
        except Exception:
            pass

    def _on_video_open(self, source: str, title: str, muted: bool, audio_source: str = "") -> None:
        if not HAVE_VIDEO or not self._video_player:
            self._log.append_log("SYS: Video playback unavailable in this Qt install.")
            return
        self._cam_stop.set()
        self._video_title_str = title or "VIDEO"
        self._video_title.setText(f"▶  {self._video_title_str[:44]}")
        self._video_split = bool(audio_source)
        self._video_kind = "video"
        self._video_pos_ms = self._video_dur_ms = 0
        self._video_paused = False
        self._image_item.setVisible(False)
        self._image_item.setPixmap(QPixmap())
        if self._video_item is not None:
            self._video_item.setVisible(True)
        self._video_mute_btn.setVisible(True)
        self._set_video_muted(bool(muted))
        url = QUrl.fromLocalFile(source) if Path(source).exists() else QUrl(source)
        self._video_player.setSource(url)
        if self._video_split and self._video_sound:
            self._video_sound.setSource(QUrl(audio_source))
        self._hud_cam_stack.setCurrentIndex(2)
        self._video_on = True
        self._sync_mic_for_video()
        self._video_player.play()
        if self._video_split and self._video_sound:
            self._video_sound.play()
            self._video_sync.start()
        QTimer.singleShot(0, self._update_connectors)

    def _on_image_open(self, path: str, title: str) -> None:
        px = QPixmap(path)
        if px.isNull():
            self._log.append_log(f"SYS: '{Path(path).name}' could not be displayed.")
            return
        self._cam_stop.set()
        if self._video_player:
            self._video_player.stop()
        if self._video_sound:
            self._video_sound.stop()
            self._video_sync.stop()
        self._video_kind = "image"
        self._video_title_str = title or Path(path).name
        self._video_title.setText(f"◈  {self._video_title_str[:44]}")
        self._video_mute_btn.setVisible(False)
        if self._video_item is not None:
            self._video_item.setVisible(False)
        self._image_item.setPixmap(px)
        self._image_item.setVisible(True)
        self._hud_cam_stack.setCurrentIndex(2)
        self._video_on = True
        self._fit_video()
        QTimer.singleShot(0, self._update_connectors)

    def _fit_video(self, *_a) -> None:
        r = self._video_widget.rect()
        if r.width() < 2 or r.height() < 2:
            return
        if self._video_kind == "image" and self._image_item.isVisible():
            self._image_item.setScale(1.0)
            br = self._image_item.boundingRect()
            if br.width() > 0 and br.height() > 0:
                self._video_scene.setSceneRect(0, 0, r.width(), r.height())
                sc = min(r.width() / br.width(), r.height() / br.height())
                self._image_item.setScale(sc)
                self._image_item.setPos((r.width() - br.width() * sc) / 2, (r.height() - br.height() * sc) / 2)
        elif self._video_item is not None:
            self._video_scene.setSceneRect(0, 0, r.width(), r.height())
            self._video_item.setSize(QSizeF(r.width(), r.height()))
            self._video_item.setPos(0, 0)

    def _on_video_close(self) -> None:
        self._video_on = False
        if self._video_player:
            self._video_player.stop()
        if self._video_sound:
            self._video_sound.stop()
            self._video_sync.stop()
        self._image_item.setVisible(False)
        self._image_item.setPixmap(QPixmap())
        self._sync_mic_for_video()
        if self._hud_cam_stack.currentIndex() == 2:
            self._hud_cam_stack.setCurrentIndex(0)
        QTimer.singleShot(0, self._update_connectors)

    def _set_video_muted(self, muted: bool) -> None:
        if self._video_audio:
            self._video_audio.setMuted(muted)
        if self._video_audio2:
            self._video_audio2.setMuted(muted)
        self._video_mute_btn.setText("🔇 SOUND OFF" if muted else "🔊 SOUND ON")
        self._sync_mic_for_video()

    def _on_video_mute(self, muted: bool) -> None:
        self._set_video_muted(muted)

    def _toggle_video_mute(self) -> None:
        cur = self._video_audio.isMuted() if self._video_audio else True
        self._set_video_muted(not cur)

    def _sync_mic_for_video(self) -> None:
        aud = self._video_audio
        sound_on = bool(self._video_on and self._video_kind == "video" and aud and not aud.isMuted())
        if sound_on and not self._muted:
            self._video_auto_muted = True
            self._toggle_mute()
        elif not sound_on and self._video_auto_muted:
            self._video_auto_muted = False
            if self._muted:
                self._toggle_mute()

    def _on_video_seek(self, seconds: float, relative: bool) -> None:
        if not self._video_player or not self._video_on:
            return
        cur = self._video_player.position() if relative else 0
        tgt = max(0, cur + int(seconds * 1000))
        self._video_player.setPosition(tgt)
        if self._video_split and self._video_sound:
            self._video_sound.setPosition(tgt)

    def _on_video_pause(self, paused: bool) -> None:
        if not self._video_player or not self._video_on:
            return
        self._video_paused = paused
        if paused:
            self._video_player.pause()
            if self._video_split and self._video_sound:
                self._video_sound.pause()
        else:
            self._video_player.play()
            if self._video_split and self._video_sound:
                self._video_sound.play()

    def _keep_video_in_sync(self) -> None:
        if self._video_player and self._video_sound and self._video_split and not self._video_paused:
            diff = abs(self._video_player.position() - self._video_sound.position())
            if diff > 350:
                self._video_sound.setPosition(self._video_player.position())

    def _on_video_position(self, pos: int) -> None:
        self._video_pos_ms = pos

    def _on_video_duration(self, dur: int) -> None:
        self._video_dur_ms = dur

    def _on_video_playback(self, state) -> None:
        pass

    def _on_video_error(self, _err, msg: str = "") -> None:
        self._log.append_log(f"SYS: Video player error: {msg or 'stream failed'}")

    def stop_video(self) -> None:
        self._video_close_sig.emit()

    def _on_file_selected(self, path: str):
        self._current_file = path
        p    = Path(path)
        cat  = _file_category(p)
        icon, _ = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        size = _fmt_size(p.stat().st_size)
        self._file_hint.setText(f"{icon}  {p.name}  ·  {size}  ·  Tell {self._assistant_name} what to do with it")
        self._log.append_log(f"FILE: {p.name} ({size}) loaded")
        if self.on_text_command:
            msg = (
                f"[FILE_UPLOADED] path={path} | name={p.name} | "
                f"type={p.suffix.lstrip('.')} | size={size} | "
                f"Briefly tell the user you can see the file '{p.name}' "
                f"({size}) has been uploaded and ask what they'd like to do with it."
            )
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()
    def notify_phone_connected(self) -> None:
        if self._remote_overlay and self._remote_overlay.isVisible():
            self._remote_overlay.mark_connected()
    def _open_remote(self):
        if not self.on_remote_clicked:
            self._log.append_log("SYS: Dashboard not running — remote unavailable.")
            return
        result = self.on_remote_clicked()
        if not result:
            self._log.append_log("SYS: Could not generate remote key.")
            return
        url    = result[0]
        key    = result[1]
        auto   = result[2] if len(result) >= 3 else ""
        manual = result[3] if len(result) >= 4 else url
        if self._remote_overlay:
            self._remote_overlay._do_close()
        cw  = self.centralWidget()
        ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
        ov  = RemoteKeyOverlay(url, key, auto_login_url=auto, manual_url=manual,
                               expiry_secs=600, parent=cw)
        ov.set_new_key_callback(self.on_remote_clicked)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.closed.connect(lambda: setattr(self, '_remote_overlay', None))
        ov.show()
        self._remote_overlay = ov
        self._log.append_log(f"SYS: Remote key generated — manual: {manual or url}")
    # ── Auto-start ──────────────────────────────────────────────────────────────
    def _check_autostart(self) -> bool:
        """Returns True if auto-start is currently registered on this OS."""
        try:
            if _OS == "Windows":
                import winreg
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ)
                try:
                    winreg.QueryValueEx(key, "SHAVIS_AI")
                    return True
                except FileNotFoundError:
                    return False
                finally:
                    winreg.CloseKey(key)
            elif _OS == "Darwin":
                return (Path.home() / "Library" / "LaunchAgents"
                        / "com.shavis.assistant.plist").exists()
            else:
                return (Path.home() / ".config" / "autostart" / "shavis.desktop").exists()
        except Exception:
            return False
    def _toggle_autostart(self):
        currently_on = self._check_autostart()
        try:
            script = str(Path(__file__).resolve().parent / "main.py")
            if _OS == "Windows":
                import winreg
                reg = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_ALL_ACCESS)
                if currently_on:
                    winreg.DeleteValue(reg, "SHAVIS_AI")
                else:
                    pythonw = Path(sys.executable).parent / "pythonw.exe"
                    exe = str(pythonw if pythonw.exists() else sys.executable)
                    winreg.SetValueEx(reg, "SHAVIS_AI", 0, winreg.REG_SZ,
                                      f'"{exe}" "{script}"')
                winreg.CloseKey(reg)
            elif _OS == "Darwin":
                plist_dir = Path.home() / "Library" / "LaunchAgents"
                plist_dir.mkdir(parents=True, exist_ok=True)
                plist = plist_dir / "com.shavis.assistant.plist"
                if currently_on:
                    plist.unlink(missing_ok=True)
                else:
                    plist.write_text(
                        '<?xml version="1.0" encoding="UTF-8"?>\n'
                        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                        '<plist version="1.0"><dict>\n'
                        '  <key>Label</key><string>com.shavis.assistant</string>\n'
                        '  <key>ProgramArguments</key><array>\n'
                        f'    <string>{sys.executable}</string>\n'
                        f'    <string>{script}</string>\n'
                        '  </array>\n'
                        '  <key>RunAtLoad</key><true/>\n'
                        '</dict></plist>\n'
                    )
            else:
                desk_dir = Path.home() / ".config" / "autostart"
                desk_dir.mkdir(parents=True, exist_ok=True)
                desk = desk_dir / "shavis.desktop"
                if currently_on:
                    desk.unlink(missing_ok=True)
                else:
                    desk.write_text(
                        "[Desktop Entry]\n"
                        f"Name={self._assistant_name}\n"
                        f"Exec={sys.executable} {script}\n"
                        "Type=Application\nTerminal=false\n"
                        "X-GNOME-Autostart-enabled=true\n"
                    )
            enabled = not currently_on
            self._update_autostart_btn(enabled)
            self._log.append_log(
                f"SYS: Auto-start {'enabled' if enabled else 'disabled'}.")
        except Exception as e:
            self._log.append_log(f"ERR: Auto-start failed — {e}")
    def _update_autostart_btn(self, enabled: bool):
        if not hasattr(self, '_autostart_btn'):
            return
        if enabled:
            self._autostart_btn.setText("◉  AUTO-START: ON")
            self._autostart_btn.setStyleSheet(f"""
                QPushButton {{
                    background: #001a08; color: {C.GREEN};
                    border: 1px solid {C.GREEN_D}; border-radius: 3px;
                    text-align: left; padding: 0 8px;
                }}
                QPushButton:hover {{ background: #002010; }}
            """)
        else:
            self._autostart_btn.setText("◉  AUTO-START: OFF")
            self._autostart_btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: {C.TEXT_DIM};
                    border: 1px solid {C.BORDER}; border-radius: 3px;
                    text-align: left; padding: 0 8px;
                }}
                QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}
            """)
    def _toggle_brief(self):
        from memory.config_manager import get_brief_enabled, save_brief_enabled
        new_val = not get_brief_enabled()
        save_brief_enabled(new_val)
        self._update_brief_btn(new_val)
    # ── Wake word settings ───────────────────────────────────────────────────
    def _wake_state(self) -> dict:
        """Combined state for the two wake-word buttons. Readiness is a cheap,
        deterministic on-disk check now (see core.wake_word.is_ready), so there
        is nothing to cache — the button never flickers to a stale value."""
        if self.wake_get_state:
            try:
                s = self.wake_get_state()
                return {"ready": bool(s.get("ready")),
                        "enabled": bool(s.get("enabled")),
                        "awake": bool(s.get("awake"))}
            except Exception:
                pass
        # Before ShavisLive has wired its callback (drawer built at startup).
        ready, enabled = False, False
        try:
            from core.wake_word import is_ready
            from memory.config_manager import get_wake_word_enabled
            ready, enabled = is_ready(), get_wake_word_enabled()
        except Exception:
            pass
        hud_state = getattr(getattr(self, "hud", None), "state", "")
        return {
            "ready": ready,
            "enabled": enabled,
            "awake": (hud_state != "SLEEPING") if hud_state else (not enabled),
        }
    def _style_wake_quick_btn(self, awake: bool, state: str = ""):
        if not hasattr(self, "_wake_quick_btn"):
            return
        sleeping = (not awake) or (state == "SLEEPING")
        if sleeping:
            self._wake_quick_btn.setText("👂  WAKE NOW")
            self._wake_quick_btn.setToolTip("Wake SHAVIS now without saying 'Hey Shavis'")
            self._wake_quick_btn.setStyleSheet(f"""
                QPushButton {{
                    background: {C.PRI_GHO}; color: {C.PRI};
                    border: 1px solid {C.PRI}; border-radius: 8px; padding: 0 12px;
                }}
                QPushButton:hover {{ background: {C.PRI}; color: {C.BG}; }}
                QPushButton:pressed {{ background: {C.PANEL}; }}
            """)
        else:
            self._wake_quick_btn.setText("😴  SLEEP")
            self._wake_quick_btn.setToolTip(
                "Put SHAVIS to sleep (mic pauses until you tap WAKE NOW, say 'Hey Shavis', or type)"
            )
            self._wake_quick_btn.setStyleSheet(f"""
                QPushButton {{
                    background: {C.PANEL2}; color: {C.TEXT_MED};
                    border: 1px solid {C.BORDER_B}; border-radius: 8px; padding: 0 12px;
                }}
                QPushButton:hover {{ color: {C.WHITE}; border-color: {C.PRI}; background: {C.PRI_GHO}; }}
                QPushButton:pressed {{ background: {C.PANEL}; }}
            """)
    def _refresh_wake_btns(self):
        if not hasattr(self, '_wake_btn'):
            return
        st = self._wake_state()
        _on = f"""
            QPushButton {{ background: #001a08; color: {C.GREEN};
                border: 1px solid {C.GREEN_D}; border-radius: 3px;
                text-align: left; padding: 0 8px; }}
            QPushButton:hover {{ background: #002010; }}"""
        _off = f"""
            QPushButton {{ background: transparent; color: {C.TEXT_DIM};
                border: 1px solid {C.BORDER}; border-radius: 3px;
                text-align: left; padding: 0 8px; }}
            QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}"""
        self._wake_btn.setEnabled(True)
        if not st["ready"]:
            self._wake_btn.setText("⬇  WAKE WORD: DOWNLOAD")
            self._wake_btn.setStyleSheet(_off)
            self._wake_sleep_btn.hide()
        elif st["enabled"]:
            self._wake_btn.setText("🎙  WAKE WORD: ON")
            self._wake_btn.setStyleSheet(_on)
            self._wake_sleep_btn.show()
            self._wake_sleep_btn.setText("😴  SLEEP NOW" if st["awake"] else "👂  WAKE NOW")
            self._wake_sleep_btn.setStyleSheet(_off)
        else:
            self._wake_btn.setText("🎙  WAKE WORD: OFF")
            self._wake_btn.setStyleSheet(_off)
            self._wake_sleep_btn.hide()
        self._style_wake_quick_btn(
            awake=st["awake"],
            state=getattr(getattr(self, "hud", None), "state", ""),
        )
    def _refresh_talk_btns(self):
        """Repaint the push-to-talk row from the saved setting."""
        if not hasattr(self, "_ptt_btn"):
            return
        from core.hotkey import chord_label
        from memory.config_manager import get_push_to_talk_enabled
        _on = f"""
            QPushButton {{ background: #001a08; color: {C.GREEN};
                border: 1px solid {C.GREEN_D}; border-radius: 3px;
                text-align: left; padding: 0 8px; }}
            QPushButton:hover {{ background: #002010; }}"""
        _off = f"""
            QPushButton {{ background: transparent; color: {C.TEXT_DIM};
                border: 1px solid {C.BORDER}; border-radius: 3px;
                text-align: left; padding: 0 8px; }}
            QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}"""
        ptt = get_push_to_talk_enabled()
        self._ptt_btn.setText(f"🎚  PUSH-TO-TALK: {chord_label()}" if ptt
                              else "🎚  PUSH-TO-TALK: OFF")
        self._ptt_btn.setStyleSheet(_on if ptt else _off)
        self._ptt_btn.setToolTip(
            "Microphone stays closed until you hold the key — nothing is sent "
            "while you are not holding it." if ptt
            else "Hold a key to talk instead of streaming the mic continuously.")

    def _refresh_hud_btn(self):
        from memory.config_manager import get_hud_style
        cur = get_hud_style()
        labels = {"face": "🧑  HUD: 3D FACE", "deck": "◈  HUD: ARC CORE", "core": "◉  HUD: 3D REACTOR"}
        pills  = {"face": "◈ HUD: FACE", "deck": "◈ HUD: ARC", "core": "◉ HUD: CORE"}
        style = f"""
            QPushButton {{ background: {C.PANEL2}; color: {C.PRI};
                border: 1px solid {C.BORDER_A}; border-radius: 3px;
                text-align: left; padding: 0 8px; }}
            QPushButton:hover {{ color: {C.WHITE}; border: 1px solid {C.BORDER_B}; }}"""
        self._hud_btn.setText(labels.get(cur, "🧑  HUD: 3D FACE"))
        self._hud_btn.setStyleSheet(style)
        self._hud_btn.setToolTip("Cycle HUD centerpiece: 3D Face → Arc Core → 3D Reactor Core")
        if hasattr(self, "_mode_hud_btn") and self._mode_hud_btn is not None:
            self._mode_hud_btn.setText(pills.get(cur, "◈ HUD: FACE"))

    def _toggle_hud_style(self):
        from memory.config_manager import get_hud_style
        order = ("face", "deck", "core")
        cur = get_hud_style()
        want = order[(order.index(cur) + 1) % len(order)] if cur in order else "face"
        self._set_hud_style(want)
        names = {"face": "3D Avatar Face", "deck": "Mark LVIII Arc Core", "core": "3D Reactor Core"}
        self._log.append_log(f"SYS: HUD switched to {names.get(want, want)}.")

    def _set_hud_style(self, want: str):
        from memory.config_manager import save_hud_style
        save_hud_style(want)
        try:
            self.hud.hud_style = want
            self.hud.start_boot()
            self.hud.update()
        except Exception:
            pass
        self._refresh_hud_btn()
        QTimer.singleShot(0, self._update_connectors)
    def _toggle_ptt(self):
        from memory.config_manager import (
    get_sleep_timeout, save_sleep_timeout,get_push_to_talk_enabled,
                                           save_push_to_talk_enabled)
        want = not get_push_to_talk_enabled()
        save_push_to_talk_enabled(want)
        scope = None
        if self.on_push_to_talk:
            try:
                scope = self.on_push_to_talk(want)
            except Exception as e:
                self._log.append_log(f"ERR: Push-to-talk failed — {e}")
                save_push_to_talk_enabled(False)
                want = False
        self._apply_ptt_shortcut(want and scope != "global")
        self._refresh_talk_btns()
    def _apply_ptt_shortcut(self, needed: bool):
        """Bind the chord inside the window when no global hook is available.
        On macOS and Linux there is no dependency-free way to read global key
        state, so the chord is at least live whenever this window has focus.
        Qt gives no key-release for a QShortcut, so a press latches the mic open
        and a short timer closes it; held down, auto-repeat keeps pushing that
        timer out, which behaves like holding a key.
        """
        from PyQt6.QtGui import QKeySequence, QShortcut
        from core.hotkey import qt_sequence
        if not needed:
            sc = getattr(self, "_ptt_sc", None)
            if sc is not None:
                sc.setEnabled(False)
                self._ptt_sc = None
            self._ptt_hold(False)
            return
        if getattr(self, "_ptt_sc", None) is not None:
            return
        self._ptt_release = QTimer(self)
        self._ptt_release.setSingleShot(True)
        self._ptt_release.setInterval(420)
        self._ptt_release.timeout.connect(lambda: self._ptt_hold(False))
        def _press():
            self._ptt_hold(True)
            self._ptt_release.start()
        self._ptt_sc = QShortcut(QKeySequence(qt_sequence()), self)
        self._ptt_sc.setAutoRepeat(True)
        self._ptt_sc.activated.connect(_press)
    def _ptt_hold(self, held: bool):
        """Report a windowed press/release to whoever owns the microphone."""
        cb = getattr(self, "ptt_hold", None)
        if cb:
            try:
                cb(bool(held))
            except Exception:
                pass
    def _toggle_wake_word(self):
        st = self._wake_state()
        if not st["ready"]:
            # First time: download openwakeword + model in a worker thread.
            self._wake_btn.setText("⬇  DOWNLOADING… (one-time)")
            self._wake_btn.setEnabled(False)
            def _work():
                try:
                    from core.wake_word import install_and_download
                    ok, msg = install_and_download(
                        logger=lambda m: self._log_sig.emit(f"SYS: {m}"))
                except Exception as e:
                    ok, msg = False, str(e)
                if ok and self.on_wake_toggle:
                    try:
                        self.on_wake_toggle(True)   # auto-enable after a successful download
                    except Exception:
                        pass
                self._wake_dl_sig.emit(ok, msg)
            threading.Thread(target=_work, daemon=True).start()
            return
        # Already downloaded → just flip enabled/disabled through ShavisLive.
        if self.on_wake_toggle:
            try:
                self.on_wake_toggle(not st["enabled"])
            except Exception:
                pass
        self._refresh_wake_btns()
    def _on_wake_install_done(self, ok: bool, msg: str):
        self._log_sig.emit(f"SYS: {'Wake word ready.' if ok else 'Wake word setup failed: ' + msg}")
        self._refresh_wake_btns()
    def _tap_wake_manual(self):
        if self.on_wake_manual:
            try:
                self.on_wake_manual()
            except Exception:
                pass
        else:
            cur = getattr(getattr(self, "hud", None), "state", "SLEEPING")
            self._apply_state("LISTENING" if cur == "SLEEPING" else "SLEEPING")
        self._refresh_wake_btns()
    def _update_brief_btn(self, enabled: bool):
        if not hasattr(self, '_brief_btn'):
            return
        if enabled:
            self._brief_btn.setText("☀  MORNING BRIEF: ON")
            self._brief_btn.setStyleSheet(f"""
                QPushButton {{
                    background: #001a08; color: {C.GREEN};
                    border: 1px solid {C.GREEN_D}; border-radius: 3px;
                    text-align: left; padding: 0 8px;
                }}
                QPushButton:hover {{ background: #002010; }}
            """)
        else:
            self._brief_btn.setText("☀  MORNING BRIEF: OFF")
            self._brief_btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: {C.TEXT_DIM};
                    border: 1px solid {C.BORDER}; border-radius: 3px;
                    text-align: left; padding: 0 8px;
                }}
                QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}
            """)
    # ── Customization ────────────────────────────────────────────────────────────
    def _open_customize(self):
        cfg = _read_full_config()
        if self._customize_overlay:
            self._customize_overlay.hide()
        cw = self.centralWidget()
        ov = CustomizeOverlay(
            cfg.get("assistant_name", "SHAVIS") or "SHAVIS",
            cfg.get("user_name", ""),
            cfg.get("ui_color", "") or DEFAULT_UI_COLOR,
            cfg.get("voice_name", ""),
            parent=cw,
        )
        ow, oh = CustomizeOverlay._OW, CustomizeOverlay._OH
        oh = min(oh, cw.height() - 16)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.on_preview = self._preview_ui_color
        ov.saved.connect(self._apply_name_update)
        if hasattr(self.hud, 'avatar_view') and self.hud.avatar_view:
            self.hud.avatar_view.hide()
        ov.show()
        self._customize_overlay = ov
        if hasattr(self, '_extra_settings') and self._extra_settings:
            def _show_extra():
                self._extra_settings.adjustSize()
                self._extra_settings.move(
                    max(0, (self.width() - self._extra_settings.width()) // 2),
                    max(0, (self.height() - self._extra_settings.height()) // 2),
                )
                self._extra_settings.show()
                self._extra_settings.raise_()
            self._customize_overlay.extra_settings_requested.connect(_show_extra)
    def _preview_ui_color(self, hex_color: str):
        """Live preview — paints the whole interface the new colour (does NOT write to config)."""
        old = current_palette()
        if apply_ui_accent(hex_color):
            retheme_all_widgets(old, current_palette())
    def _apply_name_update(self, name: str, user_name: str, ui_color: str = "",
                           voice: str = ""):
        """Update all name/theme-dependent UI elements and persist to config."""
        self._assistant_name = name.strip() or "SHAVIS"
        display = self._assistant_name.upper()
        self.setWindowTitle(f"{display} — {APP_VERSION}")
        self._title_lbl.setText(display)
        if display in ("SHAVIS", "S.H.A.V.I.S."):
            self._sub_lbl.setText("Just A Rather Very Intelligent System")
        else:
            self._sub_lbl.setText("Personal AI Assistant")
        self._log._ai_name_lc = self._assistant_name.lower()
        self.hud._assistant_name = display
        color_changed = False
        if ui_color:
            old = current_palette()
            if apply_ui_accent(ui_color):
                # Live-paint the whole interface (panels, buttons, borders, HUD)
                retheme_all_widgets(old, current_palette())
                color_changed = old["PRI"] != C.PRI
        # Voice change → persist and, if it actually changed, rebuild the Live
        # session so the new voice takes effect (it's fixed at connect time).
        voice_changed = False
        if voice:
            from memory.config_manager import get_voice, save_voice
            if voice != get_voice():
                save_voice(voice)
                voice_changed = True
        try:
            data = _read_full_config()
            data["assistant_name"] = self._assistant_name
            data["user_name"] = user_name.strip()
            if ui_color:
                data["ui_color"] = ui_color.strip().lower()
            API_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")
            self._log.append_log(f"SYS: Identity updated — {display}")
            if color_changed:
                self._log.append_log(f"SYS: UI colour applied — {ui_color}")
            if voice_changed:
                self._log.append_log(f"SYS: Voice set — {voice}")
        except Exception as e:
            self._log.append_log(f"ERR: Config save failed — {e}")
        if voice_changed and self.on_voice_change:
            self.on_voice_change()
    def _animate_fade_in(self, widget: QWidget, ms: int = 200, slide_y: int = 12) -> None:
        """Smoothly fade + glide a floating overlay without colliding with existing effects."""
        try:
            if widget.graphicsEffect() is not None:
                return
            from PyQt6.QtWidgets import QGraphicsOpacityEffect
            eff = QGraphicsOpacityEffect(widget)
            widget.setGraphicsEffect(eff)
            end_pos = widget.pos()
            start_pos = end_pos + QPointF(0, slide_y).toPoint()

            grp = QParallelAnimationGroup(widget)
            fade = QPropertyAnimation(eff, b"opacity", grp)
            fade.setDuration(ms)
            fade.setStartValue(0.0)
            fade.setEndValue(1.0)
            fade.setEasingCurve(QEasingCurve.Type.OutCubic)
            grp.addAnimation(fade)

            if slide_y:
                glide = QPropertyAnimation(widget, b"pos", grp)
                glide.setDuration(ms)
                glide.setStartValue(start_pos)
                glide.setEndValue(end_pos)
                glide.setEasingCurve(QEasingCurve.Type.OutCubic)
                grp.addAnimation(glide)

            def _cleanup():
                try:
                    widget.setGraphicsEffect(None)
                except Exception:
                    pass
            grp.finished.connect(_cleanup)
            widget._fade_anim = grp
            grp.start()
        except Exception:
            pass

    def _position_toast_banner(self) -> None:
        if not hasattr(self, "_toast_banner"):
            return
        cw = self.centralWidget()
        self._toast_banner.adjustSize()
        tw = self._toast_banner.width()
        cx = _LEFT_W + max(0, (cw.width() - _LEFT_W - _RIGHT_W - tw) // 2)
        hdr_h = self._header_widget.height() if hasattr(self, "_header_widget") else 96
        self._toast_banner.move(cx, hdr_h + 10)

    def show_toast(self, message: str, duration_ms: int = 3400) -> None:
        if not hasattr(self, "_toast_banner"):
            return
        self._toast_banner.pop(message, duration_ms=duration_ms)
        self._position_toast_banner()
        self._animate_fade_in(self._toast_banner, ms=180, slide_y=-10)

    def _on_skills_changed(self, label: str) -> None:
        try:
            from core.skill_engine import get_engine as _get_se
            tot = _get_se().stats().get("total", 3780)
            self._sk_lbl = f"{tot // 100 / 10:.1f}K+" if tot >= 1000 else str(tot)
            if hasattr(self, "_skills_btn") and self._skills_btn:
                self._skills_btn.setText(f"🔥 SKILL STORE ({self._sk_lbl})")
            if hasattr(self, "_left_store_btn") and self._left_store_btn:
                self._left_store_btn.setText(f"🔥 Viral && GitHub Store ({self._sk_lbl})")
        except Exception:
            pass
        if getattr(self, "_skills_hub_overlay", None) is not None:
            try:
                self._skills_hub_overlay.refresh_store()
            except Exception:
                pass
        if label:
            self.show_toast(f"🔥 {label}")

    def _centre_overlay(self, ov) -> None:
        """Place a floating overlay in the middle of the HUD and show it."""
        cw = self.centralWidget()
        ov.adjustSize()
        ov.setGeometry(
            max(0, (cw.width()  - ov.width())  // 2),
            max(0, (cw.height() - ov.height()) // 2),
            ov.width(), ov.height(),
        )
        ov.show()
        ov.raise_()
        self._animate_fade_in(ov)
    # ── Audio devices & Mic Calibration Studio ───────────────────────────────
    def _open_audio_devices(self):
        ov = AudioDeviceOverlay(parent=self.centralWidget())
        ov.picked.connect(self._on_audio_devices_applied)
        ov.dsp_changed.connect(self._on_mic_dsp_applied)
        ov.test_pause_changed.connect(self._on_mic_test_pause)
        self._centre_overlay(ov)
        self._audio_overlay = ov            # keep a reference so it isn't GC'd
    def _on_audio_devices_applied(self):
        self._log.append_log("SYS: Audio devices updated.")
        if self.on_audio_device_change:
            self.on_audio_device_change()
    def _on_mic_dsp_applied(self, profile: dict):
        if self.on_mic_dsp_change:
            self.on_mic_dsp_change(profile)
    def _on_mic_test_pause(self, paused: bool):
        if self.on_mic_test_pause:
            self.on_mic_test_pause(paused)
    def _open_wake_config(self):
        ov = WakeConfigOverlay(telemetry_cb=self.wake_telemetry, parent=self.centralWidget())
        ov.config_saved.connect(self._on_wake_config_applied)
        ov.test_pause_changed.connect(self._on_mic_test_pause)
        self._centre_overlay(ov)
        self._wake_cfg_overlay = ov
    def _open_desktop_pilot(self):
        ov = DesktopPilotOverlay(parent=self.centralWidget(), on_log=self._log.append_log)
        self._centre_overlay(ov)
        self._pilot_overlay_panel = ov
    def _on_wake_config_applied(self, cfg: dict):
        self._log.append_log(
            f"SYS: Wake config updated (model={cfg.get('model')}, threshold={cfg.get('threshold'):.2f}, agc={cfg.get('wake_agc')})."
        )
        if self.on_wake_config_changed:
            try:
                self.on_wake_config_changed(cfg)
            except Exception as e:
                print(f"[WakeConfig] Apply callback failed: {e}")
        self._refresh_wake_btns()
    # ── Memory panel ─────────────────────────────────────────────────────────
    def _open_memory_panel(self):
        ov = MemoryOverlay(parent=self.centralWidget())
        self._centre_overlay(ov)
        self._memory_overlay = ov
    # ── Irreversible-action confirmation ─────────────────────────────────────
    def _show_confirm_banner(self, title: str, detail: str):
        self._hide_confirm_banner()
        ov = ConfirmBanner(title, detail, parent=self.centralWidget())
        ov.answered.connect(self._on_confirm_answered)
        self._centre_overlay(ov)
        self._confirm_overlay = ov
    def _hide_confirm_banner(self):
        ov = getattr(self, "_confirm_overlay", None)
        if ov is not None:
            ov.hide()
            ov.deleteLater()
            self._confirm_overlay = None
    def _on_confirm_answered(self, accepted: bool):
        # Tear the banner down first: core.confirm.resolve() may be about to
        # shut the machine down, and a live widget mid-callback is not where you
        # want to be when that happens.
        self._hide_confirm_banner()
        try:
            from core.confirm import resolve
            resolve(bool(accepted))
        except Exception as e:
            self._log.append_log(f"ERR: Confirmation failed — {e}")
    def _open_plugin_manager(self):
        plugins = self.get_plugins() if self.get_plugins else []
        cw = self.centralWidget()
        ov = PluginManagerOverlay(plugins, parent=cw)
        ow = PluginManagerOverlay._OW
        oh = min(560, max(320, cw.height() - 48))
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.show()
        ov.raise_()
        self._animate_fade_in(ov)
        self._plugin_manager_overlay = ov   # keep a reference so it isn't GC'd
    def _open_plugin_settings(self):
        sections = self.get_plugin_settings() if self.get_plugin_settings else []
        cw = self.centralWidget()
        ov = PluginSettingsOverlay(sections, parent=cw)
        ow = PluginSettingsOverlay._OW
        oh = min(560, cw.height() - 16)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.show()
        ov.raise_()
        self._animate_fade_in(ov)
        self._plugin_settings_overlay = ov   # keep a reference so it isn't GC'd

    # ── Command Palette, Themes, and Quick Launcher Hub ──────────────────────────
    _THEMES = [
        ("CYBER CYAN", "#00d4ff"),
        ("ARC REACTOR GOLD", "#ffaa00"),
        ("MATRIX EMERALD", "#00ff88"),
        ("CRIMSON PROTOCOL", "#ff3355"),
        ("QUANTUM VIOLET", "#b366ff"),
    ]

    def _cycle_theme(self):
        cur_pri = getattr(C, "PRI", "#00d4ff").lower()
        next_theme = self._THEMES[0]
        for idx, (name, col) in enumerate(self._THEMES):
            if col.lower() == cur_pri:
                next_theme = self._THEMES[(idx + 1) % len(self._THEMES)]
                break
        self._apply_theme_color(next_theme[1], next_theme[0])

    def _apply_theme_color(self, hex_color: str, name: str = ""):
        old = current_palette()
        if apply_ui_accent(hex_color):
            retheme_all_widgets(old, current_palette())
        if hasattr(self, 'hud') and self.hud:
            self.hud._grid_cache = None   # Force grid recolor
            self.hud.update()
        if hasattr(self, '_title_lbl') and self._title_lbl:
            self._title_lbl.setStyleSheet(f"color: {C.WHITE}; background: transparent; letter-spacing: 2px;")
        if hasattr(self, '_clock_lbl') and self._clock_lbl:
            self._clock_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        if hasattr(self, '_active_mode_key'):
            self._highlight_mode_pill(self._active_mode_key)
        self._apply_state(getattr(getattr(self, 'hud', None), 'state', 'LISTENING'))
        if hasattr(self, '_log') and self._log:
            self._log.append_log(f"THEME: Palette updated to {name or hex_color.upper()}")
        self.show_toast(f"🎨 Theme: {name or hex_color.upper()}")
        self.update()

    def _search_skills_for_palette(self, query: str) -> list[dict]:
        from core.skill_engine import get_engine
        res = get_engine().search(query, enabled_only=True, limit=12)
        out = []
        for sk in res.get("items", []):
            slug = sk["slug"]
            name = sk["name"]
            out.append({
                "title": f"✨ Skill: {name}",
                "desc": f"[{sk['source']} · {sk['category']}] {sk['description'][:90]}",
                "cat": "SKILL",
                "callback": lambda s=slug, n=name: self._activate_skill_in_chat(s, n),
            })
        return out

    def _activate_skill_in_chat(self, slug: str, name: str):
        self._log.append_log(f"SKILL: Activated '{name}' ({slug})")
        cmd = f"[ACTIVATE_SKILL] Call skill_hub(action='activate', query='{slug}') and help me use the '{name}' skill right now."
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(cmd,), daemon=True).start()

    def _refresh_ota_auto_btn(self):
        if not hasattr(self, "_ota_auto_btn"):
            return
        from memory.config_manager import get_ota_enabled
        on = get_ota_enabled()
        self._ota_auto_btn.setText(f"🔔  AUTO-UPDATE: {'ON' if on else 'OFF'}")
        self._ota_auto_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {C.GREEN if on else C.TEXT_DIM};
                border: 1px solid {C.GREEN_D if on else C.BORDER};
                border-radius: 3px; text-align: left; padding: 0 8px;
            }}
            QPushButton:hover {{ color: {C.PRI}; border-color: {C.BORDER_B}; }}
        """)

    def _toggle_ota_auto(self):
        from memory.config_manager import get_ota_enabled, save_ota_enabled, save_ota_skipped_version
        new_val = not get_ota_enabled()
        save_ota_enabled(new_val)
        if new_val:
            save_ota_skipped_version("")
        self._refresh_ota_auto_btn()
        self._log.append_log(
            "OTA: Automatic startup update checks enabled."
            if new_val else "OTA: Automatic startup update checks disabled."
        )

    def _check_ota_updates(self, manual: bool = False):
        if getattr(self, "_ota_checking", False):
            return
        self._ota_checking = True
        if manual:
            self._log.append_log("OTA: Checking repository for newer SHAVIS release...")

        def _bg():
            try:
                from core.ota_updater import check_for_update
                res = check_for_update(manual=manual)
            except Exception as e:
                res = {"update_available": False, "reason": "error", "error": str(e), "current_version": "unknown"}
            finally:
                self._ota_checking = False
            self._ota_result_sig.emit(res, manual)

        threading.Thread(target=_bg, daemon=True, name="ota-check").start()

    def _on_ota_result(self, info: dict, manual: bool):
        if not isinstance(info, dict):
            return
        if info.get("update_available"):
            cw = self.centralWidget()
            if getattr(self, "_ota_overlay", None) is not None:
                try:
                    self._ota_overlay.hide()
                    self._ota_overlay.deleteLater()
                except Exception:
                    pass
            ov = OtaUpdateOverlay(info, on_log=self._log.append_log, parent=cw)
            ov.adjustSize()
            ov.setGeometry(
                (cw.width() - ov.width()) // 2,
                (cw.height() - ov.height()) // 2,
                ov.width(), ov.height(),
            )
            ov.show()
            ov.raise_()
            self._animate_fade_in(ov)
            self._ota_overlay = ov
            self._log.append_log(
                f"OTA: New version v{info.get('latest_version')} available (current v{info.get('current_version')})."
            )
        elif manual:
            reason = info.get("reason")
            if reason == "error":
                msg = f"Update check failed ({info.get('error', 'network error')})."
                self._toast_banner.pop(msg, 3600)
                self._position_toast_banner()
                self._log.append_log(f"OTA: {msg}")
            else:
                cur = info.get("current_version", "latest")
                msg = f"SHAVIS is up to date (v{cur})"
                self._toast_banner.pop(f"✓  {msg}", 3200)
                self._position_toast_banner()
                self._log.append_log(f"OTA: {msg}.")

    def _open_about(self):
        cw = self.centralWidget()
        if getattr(self, "_about_overlay", None) is not None and self._about_overlay.isVisible():
            self._about_overlay.hide()
            return
        ov = AboutOverlay(on_check_updates=lambda: self._check_ota_updates(manual=True), parent=cw)
        ov.adjustSize()
        ov.setGeometry(
            (cw.width() - ov.width()) // 2,
            (cw.height() - ov.height()) // 2,
            ov.width(), ov.height(),
        )
        ov.show()
        ov.raise_()
        self._animate_fade_in(ov)
        self._about_overlay = ov

    def _open_skills_hub(self):
        cw = self.centralWidget()
        if self._skills_hub_overlay and self._skills_hub_overlay.isVisible():
            self._skills_hub_overlay.hide()
            return
        from core.skills_hub_ui import SkillsHubOverlay
        ov = SkillsHubOverlay(current_palette(), parent=cw)
        ov.activate_requested.connect(self._activate_skill_in_chat)
        ow = min(980, max(680, cw.width() - 36))
        oh = min(650, max(440, cw.height() - 32))
        ov.setGeometry(
            (cw.width() - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.show()
        ov.raise_()
        self._animate_fade_in(ov)
        self._skills_hub_overlay = ov

    def _open_command_palette(self):
        cw = self.centralWidget()
        if hasattr(self, '_command_palette_overlay') and self._command_palette_overlay and self._command_palette_overlay.isVisible():
            self._command_palette_overlay.hide()
            return

        actions = self._build_palette_actions()
        ov = CommandPaletteOverlay(actions, skill_search_cb=self._search_skills_for_palette, parent=cw)
        ov.adjustSize()
        ov.setGeometry(
            (cw.width()  - ov.width())  // 2,
            (cw.height() - ov.height()) // 2,
            ov.width(), ov.height(),
        )
        ov.show()
        ov.raise_()
        self._animate_fade_in(ov)
        self._command_palette_overlay = ov

    def _build_palette_actions(self) -> list[dict]:
        actions = []
        
        # Tools & Apps
        actions.append({
            "title": "◈ Appearance & HUD Studio",
            "desc": "Switch 3D Face / Arc Core / 3D Reactor, Grid/Hex/Stars backdrop, motion & modules",
            "cat": "THEME",
            "callback": self._open_appearance,
        })
        actions.append({
            "title": "🤖 Engine & Providers (Local Ollama / Whisper / Piper)",
            "desc": "Configure Gemini Live vs local/custom LLM, STT & TTS pipeline",
            "cat": "SYSTEM",
            "callback": self._open_providers,
        })
        actions.append({
            "title": "◈ SI Desktop Pilot & Visual Guide",
            "desc": "Drive / Guide / Background modes, mouse speed, Esc x2 kill-switch & privacy shield",
            "cat": "CONTROL",
            "callback": self._open_desktop_pilot,
        })
        actions.append({
            "title": "🔒 Lock SHAVIS Now [Ctrl+L]",
            "desc": "Lock HUD with PBKDF2 PIN and pause mic/routines",
            "cat": "SECURITY",
            "callback": self._lock_now,
        })
        actions.append({
            "title": "✨ Open Skills Hub (3,800+ Skills)",
            "desc": "Browse, search, import from GitHub/OpenClaw, or create SKILL.md playbooks",
            "cat": "SKILLS",
            "callback": self._open_skills_hub,
        })
        actions.append({
            "title": "💼 Job Hunter (Live Search)",
            "desc": "Search live remote & local jobs, track applications, draft cover letters",
            "cat": "CAREER",
            "callback": self._prompt_job_hunter,
        })
        actions.append({
            "title": "📞 Local Lead Finder & WhatsApp",
            "desc": "Extract shop owner phone numbers & websites by city and message on WhatsApp",
            "cat": "LEADS",
            "callback": self._prompt_lead_finder,
        })
        actions.append({
            "title": "🔬 Deep Multi-Source Research",
            "desc": "Research any topic across sources and generate a cited Markdown report",
            "cat": "AI",
            "callback": self._prompt_deep_research,
        })
        actions.append({
            "title": "💰 Personal Budget & Expense HUD",
            "desc": "Open interactive expense, income & category spending tracker",
            "cat": "APP",
            "callback": self._launch_budget_ui,
        })
        actions.append({
            "title": "🧠 Smart Learning Dashboard",
            "desc": "Open interactive flashcard and active recall system",
            "cat": "APP",
            "callback": self._launch_smart_ui,
        })
        actions.append({
            "title": "📋 Smart Clipboard HUD",
            "desc": "Open floating clipboard history & formatting manager",
            "cat": "APP",
            "callback": self._launch_clipboard_ui,
        })
        actions.append({
            "title": "⏱ Neural Focus Mode",
            "desc": "Launch Pomodoro distraction-free sprint timer",
            "cat": "APP",
            "callback": self._launch_focus_ui,
        })
        actions.append({
            "title": "📝 Smart Notes Deck",
            "desc": "Open Cyberpunk notes scratchpad & knowledge base",
            "cat": "APP",
            "callback": self._launch_notes_ui,
        })
        actions.append({
            "title": "📋 Mission Task Board",
            "desc": "Open persistent daily to-do list & priority tracker",
            "cat": "APP",
            "callback": self._launch_tasks_ui,
        })
        actions.append({
            "title": "🎨 Interactive Whiteboard",
            "desc": "Open holographic sketch & drawing board",
            "cat": "APP",
            "callback": self._launch_whiteboard_ui,
        })
        actions.append({
            "title": "🚀 Quantum System Boost",
            "desc": "Optimize RAM, clean cache, and flush DNS resolver",
            "cat": "SYSTEM",
            "callback": lambda: self._execute_plugin_by_name("system_optimizer", {"action": "boost"}),
        })
        actions.append({
            "title": "📡 Network Radar",
            "desc": "Test ping latency, check IP, and audit open ports",
            "cat": "SYSTEM",
            "callback": lambda: self._execute_plugin_by_name("network_radar", {"action": "full"}),
        })
        actions.append({
            "title": "💰 Crypto & Forex Watcher",
            "desc": "Check live Bitcoin, Ethereum, and currency rates",
            "cat": "FINANCE",
            "callback": lambda: self._execute_plugin_by_name("crypto_market", {"symbol": "btc"}),
        })
        actions.append({
            "title": "📊 Hardware Spec Diagnostic",
            "desc": "Audit CPU, GPU, RAM, Disks, and OS telemetry",
            "cat": "SYSTEM",
            "callback": lambda: self._execute_plugin_by_name("system_snapshot", {"detailed": True}),
        })
        actions.append({
            "title": "🔍 Vision Screen OCR",
            "desc": "Extract visible text from screen to clipboard",
            "cat": "AI",
            "callback": lambda: self._execute_plugin_by_name("vision_ocr", {}),
        })
        actions.append({
            "title": "⚡ Quick Automation: Dev Mode",
            "desc": "Launch VS Code and initialize developer workspace",
            "cat": "MACRO",
            "callback": lambda: self._execute_plugin_by_name("quick_automation", {"routine": "dev_mode"}),
        })
        actions.append({
            "title": "⚡ Quick Automation: Clean Desktop",
            "desc": "Organize loose desktop files into dated archive",
            "cat": "MACRO",
            "callback": lambda: self._execute_plugin_by_name("quick_automation", {"routine": "clean_desktop"}),
        })

        # Themes
        for theme_name, hex_code in self._THEMES:
            actions.append({
                "title": f"🎨 Theme: {theme_name}",
                "desc": f"Switch UI accent palette to {theme_name} ({hex_code})",
                "cat": "THEME",
                "callback": lambda c=hex_code, n=theme_name: self._apply_theme_color(c, n),
            })

        # Global Controls
        actions.append({
            "title": "🎙 Toggle Microphone Active / Mute",
            "desc": "Mute or unmute speech recognition input [F4]",
            "cat": "CONTROL",
            "callback": self._toggle_mute,
        })
        actions.append({
            "title": "⛶ Toggle Fullscreen Mode",
            "desc": "Toggle fullscreen HUD display [F11]",
            "cat": "CONTROL",
            "callback": self._toggle_fullscreen,
        })
        actions.append({
            "title": "🛡 Process Guard (Top RAM/CPU)",
            "desc": "Inspect top resource-using apps & running processes",
            "cat": "SYSTEM",
            "callback": lambda: self._execute_plugin_by_name("process_guard", {"action": "top_ram"}),
        })
        actions.append({
            "title": "🎵 Media: Play / Pause",
            "desc": "Toggle system media playback (Spotify/YouTube/VLC)",
            "cat": "MEDIA",
            "callback": lambda: self._execute_plugin_by_name("media_controller", {"action": "play_pause"}),
        })
        actions.append({
            "title": "🔐 Secret Keygen: Generate Password",
            "desc": "Generate 18-char cryptographic password & copy to clipboard",
            "cat": "SECURITY",
            "callback": lambda: self._execute_plugin_by_name("secret_keygen", {"action": "password"}),
        })
        actions.append({
            "title": "🧩 Open Plugin Manager",
            "desc": "Enable or disable installed SHAVIS plugins",
            "cat": "SETTINGS",
            "callback": self._open_plugin_manager,
        })
        actions.append({
            "title": "🎙 Audio & Mic Calibration Studio",
            "desc": "Mic Boost slider, Auto-Calibrate, Noise Gate, AGC & test VU meter",
            "cat": "SETTINGS",
            "callback": self._open_audio_devices,
        })
        actions.append({
            "title": "⚙ Open Assistant Settings",
            "desc": "Customize wake word, avatar style, and voice",
            "cat": "SETTINGS",
            "callback": self._open_customize,
        })
        actions.append({
            "title": "🚀 Check for SHAVIS Updates (OTA)",
            "desc": "Check GitHub repo releases for newer versions and apply OTA update",
            "cat": "SYSTEM",
            "callback": lambda: self._check_ota_updates(manual=True),
        })
        actions.append({
            "title": "ℹ About SHAVIS & Creator",
            "desc": "Shazeb Anwar Khan · GitHub, LinkedIn & Instagram (@shazeb_s_a_k) · Build info",
            "cat": "ABOUT",
            "callback": self._open_about,
        })

        return actions

    def _execute_plugin_by_name(self, name: str, params: dict):
        cmd_text = f"Run {name}"
        if name == "system_optimizer": cmd_text = "Optimize PC"
        elif name == "network_radar": cmd_text = "Check ping"
        elif name == "crypto_market": cmd_text = "What is bitcoin price"
        elif name == "system_snapshot": cmd_text = "System specs"
        elif name == "vision_ocr": cmd_text = "OCR screen"
        elif name == "quick_automation": cmd_text = f"Enable {params.get('routine', 'dev_mode')}"
        elif name == "process_guard": cmd_text = "Show top memory processes"
        elif name == "media_controller": cmd_text = f"Media {params.get('action', 'play_pause')}"
        elif name == "secret_keygen": cmd_text = f"Generate a secure {params.get('action', 'password')}"
        self._input.setText(cmd_text)
        self._send()

    def _quick_prompt(self, prompt: str):
        if prompt == "show_plugins":
            self._open_plugin_manager()
            return
        self._input.setText(prompt)
        self._send()

    def _spawn_plugin_ui(self, filename: str):
        ui_script = _resource_dir() / "plugins" / filename
        if ui_script.exists():
            args = [sys.executable, "--run-script", str(ui_script)] if getattr(sys, "frozen", False) else [sys.executable, str(ui_script)]
            subprocess.Popen(args, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)

    def _launch_smart_ui(self):
        self._spawn_plugin_ui("_effective_learning_ui.py")

    def _launch_clipboard_ui(self):
        self._spawn_plugin_ui("_clipboard_ui.py")

    def _launch_focus_ui(self):
        self._spawn_plugin_ui("_focus_ui.py")

    def _launch_notes_ui(self):
        self._spawn_plugin_ui("_notes_ui.py")

    def _launch_tasks_ui(self):
        self._spawn_plugin_ui("_tasks_ui.py")

    def _launch_budget_ui(self):
        self._spawn_plugin_ui("_budget_ui.py")

    def _prompt_job_hunter(self):
        from PyQt6.QtWidgets import QInputDialog
        role, ok = QInputDialog.getText(self, "💼 SHAVIS Job Hunter", "Job role & location (e.g. 'Python Developer remote' or 'UI Designer Bangalore'):")
        if ok and role.strip():
            self._input.setText(f"Search live jobs for: {role.strip()}")
            self._send()

    def _prompt_lead_finder(self):
        from PyQt6.QtWidgets import QInputDialog
        q, ok = QInputDialog.getText(self, "📞 SHAVIS Lead Finder", "Business/shop type & city (e.g. 'hardware shops in Mumbai' or 'cafes in Austin'):")
        if ok and q.strip():
            self._input.setText(f"Find business phone numbers and leads for: {q.strip()}")
            self._send()

    def _prompt_deep_research(self):
        from PyQt6.QtWidgets import QInputDialog
        topic, ok = QInputDialog.getText(self, "🔬 SHAVIS Deep Research", "Research topic:")
        if ok and topic.strip():
            self._input.setText(f"Do deep research on: {topic.strip()}")
            self._send()

    def _launch_whiteboard_ui(self):
        self._spawn_plugin_ui("_whiteboard_ui.py")

    def _poll_ui_bridge(self):
        """Background UI-to-UI IPC watcher syncing Smart Learning & Whiteboard directly to HUD."""
        try:
            from core.paths import plugin_data
            bf = plugin_data("ui_bridge.json")
            if not bf.is_file():
                return
            payload = json.loads(bf.read_text(encoding="utf-8"))
            bid = str(payload.get("id") or "")
            if not bid or bid == getattr(self, "_last_bridge_id", ""):
                return
            # Ignore stale bridge events older than 30 seconds
            ts = float(payload.get("ts") or 0.0)
            if ts and (time.time() - ts) > 30.0:
                self._last_bridge_id = bid
                return
            self._last_bridge_id = bid
            kind = str(payload.get("type") or "")
            if kind in ("learning_image", "whiteboard_sync"):
                fpath = str(payload.get("path") or "").strip()
                if fpath and os.path.isfile(fpath) and hasattr(self, "_drop_zone"):
                    self._drop_zone._set_file(fpath)
                    self._log.append_log(f"SYNC: Background {kind.replace('_', ' ')} attached -> {os.path.basename(fpath)}")
                prompt = str(payload.get("prompt") or "").strip()
                if prompt and self.on_text_command:
                    threading.Thread(target=self.on_text_command, args=(prompt,), daemon=True).start()
            elif kind == "learning_text":
                txt = str(payload.get("text") or "").strip()
                if txt:
                    self._log.append_log(f"SYNC: Smart Learning selection synced ({len(txt)} chars).")
                    if self.on_text_command:
                        msg = (
                            "[SYSTEM CONTEXT: The user clicked 'Send Text to SHAVIS AI' from Smart Learning Studio "
                            f"with this passage:\n{txt[:3500]}\nPlease read/explain it cleanly.]"
                        )
                        threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()
        except Exception:
            pass

    # ── Clipboard intelligence ───────────────────────────────────────────────────
    def _on_clipboard_changed(self):
        try:
            text = QApplication.clipboard().text().strip()
            
            # --- SHAVIS IPC: Remote Image Upload Intercept ---
            if text.startswith("[ATTACH_FILE] "):
                path = text.split("[ATTACH_FILE] ")[1].strip()
                if os.path.exists(path):
                    if hasattr(self, '_drop_zone'):
                        self._drop_zone._set_file(path)
                QApplication.clipboard().clear()  # prevent loop
                return
            # -------------------------------------------------
            
            if text:
                self._clipboard_sig.emit(text)
        except Exception:
            pass
    def _show_clipboard_panel(self, text: str):
        self._clipboard_panel.show_clipboard(text)
        self._position_clipboard_panel()
    def _position_clipboard_panel(self):
        cw = self.centralWidget()
        pw = ClipboardPanel._W
        ph = self._clipboard_panel.sizeHint().height() or ClipboardPanel._H
        x = (cw.width() - pw) // 2
        y = cw.height() - ph - 6
        self._clipboard_panel.setGeometry(x, y, pw, ph)
        self._clipboard_panel.raise_()
    def _on_clipboard_action(self, cmd: str):
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(cmd,), daemon=True).start()
    # ────────────────────────────────────────────────────────────────────────────
    def _do_interrupt(self):
        if self.on_interrupt:
            self.on_interrupt()
    def _toggle_mute(self):
        self._muted = not self._muted
        self.hud.muted = self._muted
        self._style_mute_btn()
        if self._muted:
            self._apply_state("MUTED")
            self._log.append_log("SYS: Microphone muted.")
        else:
            self._apply_state("LISTENING")
            self._log.append_log("SYS: Microphone active.")
    def _style_mute_btn(self):
        if self._muted:
            self._mute_btn.setText("🔇  MICROPHONE MUTED")
            self._mute_btn.setStyleSheet(f"""
                QPushButton {{
                    background: rgba(56, 8, 22, 160); color: {C.MUTED_C};
                    border: 1px solid {C.MUTED_C}; border-radius: 8px;
                }}
            """)
        else:
            self._mute_btn.setText("🎙  MICROPHONE ACTIVE")
            self._mute_btn.setStyleSheet(f"""
                QPushButton {{
                    background: rgba(16, 240, 160, 0.12); color: {C.GREEN};
                    border: 1px solid {C.GREEN_D}; border-radius: 8px;
                }}
                QPushButton:hover {{ background: rgba(16, 240, 160, 0.22); border-color: {C.GREEN}; }}
            """)
    def _send(self):
        txt = self._input.text().strip()
        if not txt: return
        self._input.clear()
        self._log.append_log(f"You: {txt}")
        
        # Inject attached file into the prompt transparently
        send_txt = txt
        if hasattr(self, '_drop_zone'):
            attached_file = self._drop_zone.current_file()
            if attached_file:
                import os
                if os.path.exists(attached_file):
                    send_txt += f"\n\n[SYSTEM CONTEXT: The user has attached the file '{attached_file}'. You MUST analyze this file using the appropriate tool if they ask about it.]"
                    
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(send_txt,), daemon=True).start()
    def _apply_state(self, state: str):
        speaking = (state == "SPEAKING")
        state_key = (state, bool(self._muted), C.PRI)
        if (
            state_key == getattr(self, "_last_ui_state_key", None)
            and self.hud.state == state
            and self.hud.speaking == speaking
        ):
            return
        self._last_ui_state_key = state_key
        self.hud.state    = state
        self.hud.speaking = speaking
        if hasattr(self, "_wake_quick_btn"):
            st = self._wake_state()
            awake = False if state == "SLEEPING" else bool(st.get("awake", True))
            self._style_wake_quick_btn(awake=awake, state=state)
        if hasattr(self, "_hdr_state_btn"):
            _st = (state or "IDLE").upper()
            if self._muted or _st == "MUTED":
                _lbl, _col = "⊘  MUTED", C.MUTED_C
            elif _st == "SLEEPING":
                _lbl, _col = "○  SLEEPING · TAP TO WAKE", C.PRI
            elif _st == "SPEAKING":
                _lbl, _col = "◉  SPEAKING", C.ACC
            elif _st in ("THINKING", "PROCESSING"):
                _lbl, _col = f"◈  {_st}", C.ACC2
            elif _st == "LISTENING":
                _lbl, _col = "●  LISTENING · LIVE", C.GREEN
            else:
                _lbl, _col = f"●  {_st}", C.PRI
            self._hdr_state_btn.setText(_lbl)
            self._hdr_state_btn.setStyleSheet(f"""
                QPushButton {{
                    background: {C.PANEL2}; color: {_col};
                    border: 1px solid {_col}; border-radius: 14px; padding: 0 13px;
                }}
                QPushButton:hover {{ background: {C.PRI_GHO}; color: {C.WHITE}; }}
            """)
        if hasattr(self, "_wake_sleep_btn") and self._wake_sleep_btn.isVisible():
            self._wake_sleep_btn.setText("😴  SLEEP NOW" if state != "SLEEPING" else "👂  WAKE NOW")
    def _check_config(self) -> bool:
        if not API_FILE.exists(): return False
        try:
            d = json.loads(API_FILE.read_text(encoding="utf-8"))
            return bool(d.get("gemini_api_key")) and bool(d.get("os_system"))
        except Exception:
            return False
    def _show_setup(self):
        ov = SetupOverlay(self.centralWidget())
        cw = self.centralWidget()
        ow, oh = 460, 390
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.done.connect(self._on_setup_done)
        ov.show()
        self._overlay = ov
    def _on_setup_done(self, key: str, os_name: str):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        API_FILE.write_text(
            json.dumps({"gemini_api_key": key, "os_system": os_name}, indent=4),
            encoding="utf-8",
        )
        self._ready = True
        if self._overlay:
            self._overlay.hide()
            self._overlay = None
        self._apply_state("LISTENING")
        self._assistant_name = _read_full_config().get("assistant_name", "SHAVIS") or "SHAVIS"
        self._log.append_log(f"SYS: Initialised. OS={os_name.upper()}. {self._assistant_name} online.")

class _RootShim:
    def __init__(self, app: QApplication):
        self._app = app
    def mainloop(self):
        self._app.exec()
    def protocol(self, *_):
        pass

class ShavisUI:
    def __init__(self, face_path: str, size=None):
        _apply_windows_app_id()
        self._app = QApplication.instance() or QApplication(sys.argv)
        self._app.setStyle("Fusion")
        ico_path = _ensure_shavis_icon_path()
        if ico_path is not None:
            self._app.setWindowIcon(QIcon(str(ico_path)))
        self._win = MainWindow(face_path)
        try:
            from core import hud_overlay
            hud_overlay.attach(self._win)
        except Exception as _he:
            print(f"[HUDOverlay] attach skipped: {_he}")
        self.root = _RootShim(self._app)
        self._win.show()
        _apply_win32_window_icon(self._win, ico_path or getattr(self._win, "_ico_path", None))
    @property
    def muted(self) -> bool:
        return self._win._muted
    @muted.setter
    def muted(self, v: bool):
        if v != self._win._muted:
            self._win._toggle_mute()
    @property
    def current_file(self) -> str | None:
        return self._win._drop_zone.current_file()
    @property
    def on_text_command(self):
        return self._win.on_text_command
    @on_text_command.setter
    def on_text_command(self, cb):
        self._win.on_text_command = cb
    @property
    def on_remote_clicked(self):
        return self._win.on_remote_clicked
    @on_remote_clicked.setter
    def on_remote_clicked(self, cb):
        self._win.on_remote_clicked = cb
    @property
    def on_interrupt(self):
        return self._win.on_interrupt
    @on_interrupt.setter
    def on_interrupt(self, cb):
        self._win.on_interrupt = cb
    @property
    def on_voice_change(self):
        return self._win.on_voice_change
    @on_voice_change.setter
    def on_voice_change(self, cb):
        self._win.on_voice_change = cb
    @property
    def on_audio_device_change(self):
        return self._win.on_audio_device_change
    @on_audio_device_change.setter
    def on_audio_device_change(self, cb):
        self._win.on_audio_device_change = cb
    @property
    def on_mic_dsp_change(self):
        return self._win.on_mic_dsp_change
    @on_mic_dsp_change.setter
    def on_mic_dsp_change(self, cb):
        self._win.on_mic_dsp_change = cb
    @property
    def on_mic_test_pause(self):
        return self._win.on_mic_test_pause
    @on_mic_test_pause.setter
    def on_mic_test_pause(self, cb):
        self._win.on_mic_test_pause = cb
    @property
    def on_call_hold(self):
        return self._win.on_call_hold
    @on_call_hold.setter
    def on_call_hold(self, cb):
        self._win.on_call_hold = cb
    def show_confirm(self, title: str, detail: str) -> None:
        """Thread-safe: raise the irreversible-action gate. Called from action
        handlers running in executor threads, so it goes through a signal."""
        self._win._confirm_sig.emit(str(title)[:120], str(detail)[:300])
    def hide_confirm(self) -> None:
        """Thread-safe: take the gate down."""
        self._win._confirm_hide_sig.emit()
    @property
    def get_plugins(self):
        return self._win.get_plugins
    @get_plugins.setter
    def get_plugins(self, cb):
        self._win.get_plugins = cb
    @property
    def get_plugin_settings(self):
        return self._win.get_plugin_settings
    @get_plugin_settings.setter
    def get_plugin_settings(self, cb):
        self._win.get_plugin_settings = cb
    @property
    def on_wake_toggle(self):
        return self._win.on_wake_toggle
    @on_wake_toggle.setter
    def on_wake_toggle(self, cb):
        self._win.on_wake_toggle = cb
    @property
    def on_wake_manual(self):
        return self._win.on_wake_manual
    @on_wake_manual.setter
    def on_wake_manual(self, cb):
        self._win.on_wake_manual = cb
    @property
    def wake_get_state(self):
        return self._win.wake_get_state
    @wake_get_state.setter
    def wake_get_state(self, cb):
        self._win.wake_get_state = cb
    def set_audio_level(self, level: float) -> None:
        """Thread-safe: feed a 0.0–1.0 live audio level to the HUD waveform.
        Called from the audio threads; a plain float store is atomic under the
        GIL, so no signal/lock is needed for this cosmetic value."""
        try:
            self._win.hud.set_audio_level(level)
        except Exception:
            pass
    def glance(self, dx: float, dy: float, hold: float = 1.1) -> None:
        """Ask the avatar to look somewhere for a moment (see HoloAvatar.glance)."""
        try:
            if self._avatar is not None:
                self._avatar.glance(dx, dy, hold)
        except Exception:
            pass
    @property
    def ptt_hold(self):
        return self._win.ptt_hold
    @ptt_hold.setter
    def ptt_hold(self, cb):
        self._win.ptt_hold = cb
    @property
    def on_push_to_talk(self):
        return self._win.on_push_to_talk
    @on_push_to_talk.setter
    def on_push_to_talk(self, cb):
        self._win.on_push_to_talk = cb
    def push_visemes(self, frames, hop: float, at: float) -> None:
        """Thread-safe: post a schedule of (level, openness, width) mouth frames
        for SHAVIS's own speech. `at` is the wall-clock time the batch begins to
        sound, not the time of the call. See HudCanvas.push_visemes()."""
        try:
            self._win.hud.push_visemes(frames, hop, at)
        except Exception:
            pass
    def notify_phone_connected(self) -> None:
        self._win.notify_phone_connected()
    def set_state(self, state: str):
        self._win._state_sig.emit(state)
    def write_log(self, text: str):
        self._win._log_sig.emit(text)
    def wait_for_api_key(self):
        while not self._win._ready:
            time.sleep(0.1)
    def show_content(self, title: str, text: str):
        """Thread-safe: display content in the panel below the HUD."""
        self._win._content_sig.emit(title[:48], text[:4000])
    def open_skills_hub(self) -> None:
        """Thread-safe: toggle the Skills Hub overlay on screen."""
        self._win._skills_sig.emit()
    def notify_skills_changed(self, label: str = "") -> None:
        """Thread-safe: refresh Skill Store & show animated toast when AI installs/toggles a skill."""
        self._win._skills_changed_sig.emit(str(label or ""))
    def show_quiz(self, topic: str, questions, grade=None) -> None:
        """Thread-safe: put an interactive quiz on the board.
        `grade(question, given)` decides each answer — the plugin supplies it so
        the marking rules live with the questions rather than being duplicated
        here. Returning None from it means "SHAVIS should judge this one", which
        is how open answers and near-miss gap-fills are handled.
        Returns immediately: the user answers at their own pace and the finished
        result is delivered back through on_text_command.
        """
        self._win._quiz_sig.emit(str(topic or ""), list(questions or []), grade)
    def hide_quiz(self) -> None:
        """Thread-safe: clear any quiz currently on the board."""
        self._win._quiz_hide_sig.emit()
    def show_review(self, title: str, summary: str, findings, unclear=None) -> None:
        """Thread-safe: lay a document review into the panel below the HUD.
        `findings` is a list of {heading, detail, severity, quote, suggestion};
        severity is one of 'serious' / 'caution' / 'note' and decides colour and
        order here, so the caller supplies no styling of its own.
        """
        self._win._review_sig.emit(str(title or ""), str(summary or ""),
                                   list(findings or []), list(unclear or []))
    def prompt_reconfig(self):
        """Thread-safe: show the API key setup overlay (e.g. after an auth error)."""
        self._win._ready = False
        self._win._reconfig_sig.emit()
    def show_camera_frame(self, img_bytes: bytes):
        """Thread-safe: show a webcam frame in the small overlay (screen captures)."""
        self._win._camera_sig.emit(img_bytes)
    def start_camera_stream(self) -> None:
        """Thread-safe: start live camera feed in the full HUD area."""
        self._win.start_camera_stream()
    def stop_camera_stream(self) -> None:
        """Thread-safe: stop the live camera feed."""
        self._win.stop_camera_stream()
    @property
    def assistant_name(self) -> str:
        return self._win._assistant_name
    def start_speaking(self):
        self.set_state("SPEAKING")
    def stop_speaking(self):
        if not self.muted:
            self.set_state("LISTENING")