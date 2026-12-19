"""gui/theme.py — Unified SHAVIS SI Obsidian Glass + Mark LVIII palette & helpers."""
from __future__ import annotations

import colorsys
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication

if platform.system() == "Windows":
    _WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
else:
    _WIN_HIDE: dict = {}

os.environ.setdefault("QT_LOGGING_RULES", "qt.multimedia.*=false")

try:
    from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PyQt6.QtMultimediaWidgets import QGraphicsVideoItem
    HAVE_VIDEO = True
except Exception:
    HAVE_VIDEO = False
    QAudioOutput = None
    QMediaPlayer = None
    QGraphicsVideoItem = None

try:
    from core.avatar import HoloAvatar
except Exception:
    HoloAvatar = None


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


BASE_DIR   = _base_dir()
CONFIG_DIR = BASE_DIR / "config"
API_FILE   = CONFIG_DIR / "api_keys.json"


def _read_full_config() -> dict:
    try:
        return json.loads(API_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


APP_VERSION  = "SHAVIS SI"
APP_PROTOCOL = "SI"

_DEFAULT_W, _DEFAULT_H = 1280, 860
_MIN_W,     _MIN_H     = 960, 680
_LEFT_W  = 236
_RIGHT_W = 374

_OS = platform.system()


class C:
    BG        = "#03080e"
    PANEL     = "#07121e"
    PANEL2    = "#0a1828"
    BORDER    = "#12354a"
    BORDER_B  = "#1f5a7a"
    BORDER_A  = "#15435e"
    PRI       = "#00d4ff"
    PRI_DIM   = "#0e86a8"
    PRI_GHO   = "#09283c"
    ACC       = "#ff7b29"
    ACC2      = "#ffd147"
    AMB       = "#ffb547"
    GREEN     = "#10f0a0"
    GREEN_D   = "#0b9a66"
    RED       = "#ff4769"
    MUTED_C   = "#ff4769"
    TEXT      = "#c7eefc"
    TEXT_DIM  = "#4b7b91"
    TEXT_MED  = "#7bbad0"
    WHITE     = "#eef9ff"
    DARK      = "#050d16"
    BAR_BG    = "#112233"


_HUE_LINKED = (
    "BG", "PANEL", "PANEL2", "BORDER", "BORDER_B", "BORDER_A",
    "PRI", "PRI_DIM", "PRI_GHO", "TEXT", "TEXT_DIM", "TEXT_MED",
    "WHITE", "DARK", "BAR_BG",
)
_PALETTE_DEFAULTS: dict[str, str] = {k: getattr(C, k) for k in _HUE_LINKED}
DEFAULT_UI_COLOR = _PALETTE_DEFAULTS["PRI"]


def apply_ui_accent(accent_hex: str) -> bool:
    accent_hex = (accent_hex or "").strip().lower()
    if not (accent_hex.startswith("#") and len(accent_hex) == 7):
        return False
    try:
        int(accent_hex[1:], 16)
    except ValueError:
        return False

    def _hsv(h: str) -> tuple[float, float, float]:
        return colorsys.rgb_to_hsv(int(h[1:3], 16) / 255.0, int(h[3:5], 16) / 255.0, int(h[5:7], 16) / 255.0)

    base_h = _hsv(_PALETTE_DEFAULTS["PRI"])[0]
    acc_h, acc_s, _ = _hsv(accent_hex)
    dh = acc_h - base_h
    grey = acc_s < 0.08
    for key, hex0 in _PALETTE_DEFAULTS.items():
        h, s, v = _hsv(hex0)
        if grey:
            s *= 0.15
        r, g, b = colorsys.hsv_to_rgb((h + dh) % 1.0, s, v)
        setattr(C, key, "#{:02x}{:02x}{:02x}".format(int(r * 255 + 0.5), int(g * 255 + 0.5), int(b * 255 + 0.5)))
    return True


def current_palette() -> dict[str, str]:
    return {k: getattr(C, k) for k in _HUE_LINKED}


def retheme_all_widgets(old: dict[str, str], new: dict[str, str]) -> None:
    mapping = {old[k].lower(): new[k].lower()
               for k in old if old[k].lower() != new.get(k, old[k]).lower()}
    if not mapping:
        return
    app = QApplication.instance()
    if app is None:
        return
    for w in app.allWidgets():
        try:
            ss = w.styleSheet()
            if ss:
                s2 = ss
                for o, n in mapping.items():
                    if o in s2:
                        s2 = s2.replace(o, n)
                if s2 != ss:
                    w.setStyleSheet(s2)
            w.update()
        except Exception:
            pass


def qcol(h: str, a: int = 255) -> QColor:
    c = QColor(h)
    c.setAlpha(a)
    return c
