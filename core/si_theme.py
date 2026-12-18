"""
core/si_theme.py — Unified Super-Intelligence (SI) Obsidian Glass Theme & Window Helpers.

Shared by main HUD and standalone plugin studios (Smart Learning, Whiteboard,
Focus, Notes, Tasks, Budget, Clipboard) so every window matches the user's chosen
accent palette, applies Windows AppUserModelID + shavis.ico cleanly, and animates
into view smoothly.
"""
from __future__ import annotations

import colorsys
import json
import platform
import sys
from pathlib import Path
from typing import Optional


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def _resource_dir() -> Path:
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            p = Path(meipass)
            if (p / "core").is_dir():
                return p
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


APP_USER_MODEL_ID = "ShazebAnwarKhan.SHAVIS.Assistant.1"

_DEFAULTS: dict[str, str] = {
    "BG":       "#03080e",
    "DARK":     "#050d16",
    "PANEL":    "#07121e",
    "PANEL2":   "#0a1828",
    "BORDER":   "#12354a",
    "BORDER_B": "#1f5a7a",
    "PRI":      "#00d4ff",
    "PRI_DIM":  "#0e86a8",
    "PRI_GHO":  "#09283c",
    "TEXT":     "#c7eefc",
    "TEXT_MED": "#7bbad0",
    "TEXT_DIM": "#4b7b91",
    "WHITE":    "#eef9ff",
    "GREEN":    "#10f0a0",
    "ACC":      "#ff7b29",
    "ACC2":     "#ffd147",
    "RED":      "#ff4769",
}


def read_ui_accent() -> str:
    """Read saved ui_color hex from config/api_keys.json, falling back to default cyan."""
    for cfg in (
        _base_dir() / "config" / "api_keys.json",
        _resource_dir() / "config" / "api_keys.json",
    ):
        try:
            if cfg.is_file():
                val = str(json.loads(cfg.read_text(encoding="utf-8")).get("ui_color") or "").strip().lower()
                if val.startswith("#") and len(val) == 7:
                    int(val[1:], 16)
                    return val
        except Exception:
            pass
    return _DEFAULTS["PRI"]


def derive_palette(accent_hex: Optional[str] = None) -> dict[str, str]:
    """Return a cohesive obsidian-glass palette shifted smoothly to accent_hex."""
    target = (accent_hex or read_ui_accent()).strip().lower()
    pal = dict(_DEFAULTS)
    if not (target.startswith("#") and len(target) == 7):
        return pal
    try:
        int(target[1:], 16)
    except ValueError:
        return pal

    def _hsv(h: str) -> tuple[float, float, float]:
        return colorsys.rgb_to_hsv(int(h[1:3], 16) / 255.0, int(h[3:5], 16) / 255.0, int(h[5:7], 16) / 255.0)

    base_h = _hsv(_DEFAULTS["PRI"])[0]
    acc_h, acc_s, _ = _hsv(target)
    dh = acc_h - base_h
    grey = acc_s < 0.08
    for key in ("BG", "DARK", "PANEL", "PANEL2", "BORDER", "BORDER_B", "PRI", "PRI_DIM", "PRI_GHO", "TEXT", "TEXT_MED", "TEXT_DIM", "WHITE"):
        h, s, v = _hsv(_DEFAULTS[key])
        if grey:
            s *= 0.15
        r, g, b = colorsys.hsv_to_rgb((h + dh) % 1.0, s, v)
        pal[key] = "#{:02x}{:02x}{:02x}".format(int(r * 255 + 0.5), int(g * 255 + 0.5), int(b * 255 + 0.5))
    return pal


def find_shavis_icon() -> Optional[Path]:
    """Locate shavis.ico in config or resource directories."""
    for p in (
        _base_dir() / "config" / "shavis.ico",
        _resource_dir() / "config" / "shavis.ico",
        Path(__file__).resolve().parent.parent / "config" / "shavis.ico",
    ):
        try:
            if p.is_file() and p.stat().st_size > 100:
                return p
        except Exception:
            pass
    return None


def apply_window_branding(win, app=None) -> None:
    """Apply explicit Windows AppUserModelID, QIcon, and native Win32 HICON."""
    if platform.system() == "Windows":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        except Exception:
            pass
    ico = find_shavis_icon()
    if ico is None:
        return
    try:
        from PyQt6.QtGui import QIcon
        qicon = QIcon(str(ico))
        if app is not None:
            app.setWindowIcon(qicon)
        win.setWindowIcon(qicon)
    except Exception:
        pass
    if platform.system() == "Windows":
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
            hwnd = int(win.winId())
            h16 = user32.LoadImageW(None, str(ico), 1, 16, 16, 0x0010)
            h256 = user32.LoadImageW(None, str(ico), 1, 256, 256, 0x0010)
            win._win32_hicons = [h for h in (h16, h256) if h]
            if h16:
                user32.SendMessageW(hwnd, 0x0080, 0, h16)
            if h256:
                user32.SendMessageW(hwnd, 0x0080, 1, h256)
        except Exception:
            pass


def animate_window_fade_in(win, duration_ms: int = 200) -> None:
    """Smooth opacity ease-in when a plugin window opens."""
    try:
        from PyQt6.QtCore import QEasingCurve, QPropertyAnimation
        win.setWindowOpacity(0.0)
        anim = QPropertyAnimation(win, b"windowOpacity", win)
        anim.setDuration(duration_ms)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        win._si_fade_anim = anim
        anim.start()
    except Exception:
        try:
            win.setWindowOpacity(1.0)
        except Exception:
            pass


def build_plugin_stylesheet(pal: Optional[dict[str, str]] = None) -> str:
    """Unified SI glassmorphic stylesheet shared across standalone plugin studios."""
    p = pal or derive_palette()
    return f"""
        QMainWindow, QWidget#SiRoot {{
            background: qradialgradient(cx:0.5, cy:0.0, radius:1.1, fx:0.5, fy:0.0,
                stop:0 {p['PANEL2']}, stop:0.45 {p['DARK']}, stop:1 {p['BG']});
            color: {p['WHITE']};
            font-family: 'Segoe UI', system-ui, sans-serif;
        }}
        QFrame#SiCard {{
            background: rgba(7, 18, 30, 0.86);
            border: 1px solid {p['BORDER']};
            border-top: 1px solid {p['BORDER_B']};
            border-radius: 14px;
        }}
        QFrame#SiHeader {{
            background: rgba(5, 13, 22, 0.92);
            border: 1px solid {p['BORDER']};
            border-bottom: 1px solid {p['BORDER_B']};
            border-radius: 14px;
        }}
        QLabel {{
            color: {p['TEXT']};
            background: transparent;
            border: none;
        }}
        QLineEdit, QComboBox, QTextEdit, QPlainTextEdit {{
            background: {p['BG']};
            color: {p['WHITE']};
            border: 1px solid {p['BORDER']};
            border-radius: 8px;
            padding: 7px 10px;
            font-size: 12px;
            selection-background-color: {p['PRI_GHO']};
        }}
        QLineEdit:focus, QComboBox:focus, QTextEdit:focus, QPlainTextEdit:focus {{
            border: 1px solid {p['PRI']};
        }}
        QListWidget {{
            background: {p['BG']};
            color: {p['TEXT']};
            border: 1px solid {p['BORDER']};
            border-radius: 10px;
            padding: 4px;
            outline: none;
        }}
        QListWidget::item {{
            padding: 8px 10px;
            margin: 2px 0;
            border-radius: 6px;
            border: 1px solid transparent;
        }}
        QListWidget::item:hover {{
            background: {p['PANEL']};
            border-color: {p['BORDER']};
        }}
        QListWidget::item:selected {{
            background: {p['PRI_GHO']};
            color: {p['WHITE']};
            border: 1px solid {p['PRI']};
        }}
        QPushButton {{
            background: {p['PANEL']};
            color: {p['PRI']};
            border: 1px solid {p['BORDER_B']};
            border-radius: 8px;
            padding: 7px 13px;
            font-weight: 600;
            font-size: 11px;
        }}
        QPushButton:hover {{
            background: {p['PRI_GHO']};
            color: {p['WHITE']};
            border-color: {p['PRI']};
        }}
        QPushButton:pressed {{
            background: {p['DARK']};
        }}
        QPushButton#SiPrimary {{
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                stop:0 {p['PRI_DIM']}, stop:1 {p['PRI']});
            color: #02080d;
            border: 1px solid {p['WHITE']};
            font-weight: 700;
        }}
        QPushButton#SiPrimary:hover {{
            background: {p['WHITE']};
            color: #02080d;
        }}
        QPushButton#SiDanger {{
            background: rgba(52, 10, 22, 0.72);
            color: {p['RED']};
            border: 1px solid rgba(255, 71, 105, 0.45);
        }}
        QPushButton#SiDanger:hover {{
            background: rgba(120, 18, 42, 0.9);
            color: #ffffff;
            border-color: {p['RED']};
        }}
        QScrollBar:vertical {{
            background: transparent;
            width: 7px;
            margin: 2px;
        }}
        QScrollBar::handle:vertical {{
            background: {p['BORDER_B']};
            border-radius: 3px;
            min-height: 24px;
        }}
        QScrollBar::handle:vertical:hover {{
            background: {p['PRI']};
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
            height: 0px;
        }}
        QSplitter::handle {{
            background: transparent;
            width: 8px;
        }}
    """
