"""
core/hud_overlay.py — Click-through PyQt6 desktop annotation & visual guide overlay.

Renders target highlight boxes, pulsing focus circles, directional arrows,
numbered step badges, frosted callout cards, Set-of-Mark `#N` element tags,
and an unobtrusive active-pilot status pill directly over the desktop without
stealing keyboard focus or blocking mouse clicks.

Thread-safe: background action threads call `box()`, `circle()`, `arrow()`,
`step()`, `card()`, `elements()`, `pilot_banner()`, or `clear()`, which marshal
onto the Qt GUI thread via Qt signals. Degrades silently in headless mode.
"""
from __future__ import annotations

import math
import threading
import time
import uuid
from typing import Any

_COLORS = {
    "cyan": (0, 229, 255),
    "blue": (59, 130, 246),
    "green": (16, 185, 129),
    "emerald": (16, 185, 129),
    "amber": (245, 158, 11),
    "yellow": (250, 204, 21),
    "orange": (249, 115, 22),
    "red": (239, 68, 68),
    "pink": (236, 72, 153),
    "purple": (168, 85, 247),
    "white": (248, 250, 252),
}


def _parse_rgb(color: str | None) -> tuple[int, int, int]:
    c = str(color or "cyan").strip().lower()
    if c in _COLORS:
        return _COLORS[c]
    if c.startswith("#") and len(c) in (7, 9):
        try:
            return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)
        except ValueError:
            pass
    return _COLORS["cyan"]


class _OverlayService:
    """Thread-safe coordinator connecting action threads to the Qt desktop overlay."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._widget = None
        self._items: dict[str, dict] = {}
        self._banner: tuple[str, str] | None = None  # (text, mode)

    def attach(self, parent_widget=None) -> bool:
        """Create and bind the transparent click-through overlay on the Qt GUI thread."""
        try:
            from PyQt6.QtCore import QTimer, Qt, pyqtSignal
            from PyQt6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
            from PyQt6.QtWidgets import QApplication, QWidget
        except Exception:
            return False

        if QApplication.instance() is None:
            return False

        with self._lock:
            if self._widget is not None:
                return True

        service = self

        class _Canvas(QWidget):
            _refresh_sig = pyqtSignal()

            def __init__(self):
                super().__init__(None)
                self.setWindowFlags(
                    Qt.WindowType.FramelessWindowHint
                    | Qt.WindowType.WindowStaysOnTopHint
                    | Qt.WindowType.Tool
                    | Qt.WindowType.WindowTransparentForInput
                    | Qt.WindowType.WindowDoesNotAcceptFocus
                )
                self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
                self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

                self._vx = 0
                self._vy = 0
                self._sync_geometry()

                self._refresh_sig.connect(self._apply_state, Qt.ConnectionType.QueuedConnection)
                self._sweep_timer = QTimer(self)
                self._sweep_timer.timeout.connect(self._tick)
                self._sweep_timer.start(250)

            def _sync_geometry(self) -> None:
                app = QGuiApplication.instance()
                if not app:
                    return
                rect = None
                for scr in app.screens():
                    g = scr.geometry()
                    rect = g if rect is None else rect.united(g)
                if rect is not None:
                    self._vx = rect.x()
                    self._vy = rect.y()
                    self.setGeometry(rect)

            def _tick(self) -> None:
                if service._prune_expired() or service._has_active():
                    self._apply_state()

            def _apply_state(self) -> None:
                has = service._has_active()
                if has:
                    self._sync_geometry()
                    if not self.isVisible():
                        self.show()
                        self.raise_()
                    self.update()
                else:
                    if self.isVisible():
                        self.hide()

            def paintEvent(self, _ev) -> None:
                items, banner = service._snapshot()
                if not items and not banner:
                    return
                p = QPainter(self)
                p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
                ox, oy = self._vx, self._vy

                for it in items:
                    kind = it["kind"]
                    r, g, b = _parse_rgb(it.get("color"))
                    stroke = QColor(r, g, b, 235)
                    fill = QColor(r, g, b, 34)
                    label = it.get("label") or ""

                    if kind == "box":
                        x, y = int(it["x"] - ox), int(it["y"] - oy)
                        w, h = max(8, int(it["w"])), max(8, int(it["h"]))
                        p.setPen(QPen(stroke, 2.5))
                        p.setBrush(fill)
                        p.drawRoundedRect(x, y, w, h, 6, 6)
                        if label:
                            self._draw_tag(p, x, max(4, y - 24), label, stroke)

                    elif kind == "circle":
                        cx, cy = int(it["x"] - ox), int(it["y"] - oy)
                        rad = max(8, int(it["r"]))
                        p.setPen(QPen(QColor(r, g, b, 110), 6.0))
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.drawEllipse(cx - rad - 3, cy - rad - 3, (rad + 3) * 2, (rad + 3) * 2)
                        p.setPen(QPen(stroke, 2.5))
                        p.setBrush(fill)
                        p.drawEllipse(cx - rad, cy - rad, rad * 2, rad * 2)
                        if label:
                            self._draw_tag(p, cx - rad, max(4, cy - rad - 26), label, stroke)

                    elif kind == "arrow":
                        x1, y1 = float(it["x1"] - ox), float(it["y1"] - oy)
                        x2, y2 = float(it["x2"] - ox), float(it["y2"] - oy)
                        p.setPen(QPen(stroke, 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                        p.drawLine(int(x1), int(y1), int(x2), int(y2))
                        ang = math.atan2(y2 - y1, x2 - x1)
                        head_len = 14.0
                        a1 = ang + math.pi * 0.82
                        a2 = ang - math.pi * 0.82
                        path = QPainterPath()
                        path.moveTo(x2, y2)
                        path.lineTo(x2 + head_len * math.cos(a1), y2 + head_len * math.sin(a1))
                        path.lineTo(x2 + head_len * math.cos(a2), y2 + head_len * math.sin(a2))
                        path.closeSubpath()
                        p.fillPath(path, stroke)
                        if label:
                            self._draw_tag(p, int(x1), int(y1) - 24, label, stroke)

                    elif kind == "step":
                        cx, cy = int(it["x"] - ox), int(it["y"] - oy)
                        num = str(it.get("num", 1))
                        p.setPen(QPen(QColor(255, 255, 255, 220), 2.0))
                        p.setBrush(QColor(r, g, b, 235))
                        p.drawEllipse(cx - 14, cy - 14, 28, 28)
                        p.setPen(QColor(8, 13, 22))
                        p.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
                        p.drawText(cx - 14, cy - 14, 28, 28, Qt.AlignmentFlag.AlignCenter, num)
                        if label:
                            self._draw_tag(p, cx + 18, cy - 12, label, stroke)

                    elif kind == "card":
                        cx, cy = int(it["x"] - ox), int(it["y"] - oy)
                        lines = str(it.get("text") or "").splitlines()[:6] or [""]
                        p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                        fm = p.fontMetrics()
                        tw = max(fm.horizontalAdvance(ln) for ln in lines) + 22
                        th = len(lines) * (fm.height() + 3) + 14
                        rx = max(8, min(self.width() - tw - 8, cx))
                        ry = max(8, min(self.height() - th - 8, cy))
                        p.setPen(QPen(stroke, 1.8))
                        p.setBrush(QColor(11, 18, 30, 232))
                        p.drawRoundedRect(rx, ry, tw, th, 8, 8)
                        p.setPen(QColor(241, 245, 249))
                        ty = ry + 8 + fm.ascent()
                        for ln in lines:
                            p.drawText(rx + 11, ty, ln)
                            ty += fm.height() + 3

                    elif kind == "mark":
                        mx, my = int(it["x"] - ox), int(it["y"] - oy)
                        mw, mh = max(6, int(it["w"])), max(6, int(it["h"]))
                        tag = f"#{it['id']}"
                        p.setPen(QPen(QColor(0, 229, 255, 165), 1.4))
                        p.setBrush(QColor(0, 229, 255, 18))
                        p.drawRoundedRect(mx, my, mw, mh, 3, 3)
                        p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
                        fm = p.fontMetrics()
                        bw = fm.horizontalAdvance(tag) + 8
                        bh = fm.height() + 2
                        bx = max(2, mx)
                        by = max(2, my - bh + 2)
                        p.setPen(QPen(QColor(0, 229, 255, 235), 1.0))
                        p.setBrush(QColor(8, 17, 29, 225))
                        p.drawRoundedRect(bx, by, bw, bh, 3, 3)
                        p.setPen(QColor(0, 240, 255))
                        p.drawText(bx + 4, by + fm.ascent() + 1, tag)

                if banner:
                    btext, bmode = banner
                    p.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
                    fm = p.fontMetrics()
                    bw = min(self.width() - 40, fm.horizontalAdvance(btext) + 34)
                    bh = 30
                    bx = (self.width() - bw) // 2
                    by = 12
                    p_color = QColor(16, 185, 129, 235) if bmode == "guide" else QColor(0, 229, 255, 235)
                    p.setPen(QPen(p_color, 1.5))
                    p.setBrush(QColor(9, 15, 26, 232))
                    p.drawRoundedRect(bx, by, bw, bh, 15, 15)
                    p.setPen(QColor(241, 245, 249))
                    p.drawText(bx, by, bw, bh, Qt.AlignmentFlag.AlignCenter, btext)

                p.end()

            def _draw_tag(self, p, x: int, y: int, text: str, border_color) -> None:
                p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                fm = p.fontMetrics()
                tw = fm.horizontalAdvance(text) + 16
                th = fm.height() + 6
                rx = max(4, min(self.width() - tw - 4, x))
                ry = max(4, min(self.height() - th - 4, y))
                p.setPen(QPen(border_color, 1.4))
                p.setBrush(QColor(9, 15, 26, 232))
                p.drawRoundedRect(rx, ry, tw, th, 5, 5)
                p.setPen(QColor(241, 245, 249))
                p.drawText(rx + 8, ry + fm.ascent() + 3, text)

        try:
            canvas = _Canvas()
            with self._lock:
                self._widget = canvas
            return True
        except Exception as e:
            print(f"[HUDOverlay] Overlay unavailable: {e}")
            return False

    def _emit_refresh(self) -> None:
        w = self._widget
        if w is not None:
            try:
                w._refresh_sig.emit()
            except Exception:
                pass

    def _prune_expired(self) -> bool:
        now = time.monotonic()
        changed = False
        with self._lock:
            dead = [k for k, v in self._items.items() if v.get("exp") and now >= v["exp"]]
            for k in dead:
                del self._items[k]
                changed = True
        return changed

    def _has_active(self) -> bool:
        with self._lock:
            return bool(self._items or self._banner)

    def _snapshot(self) -> tuple[list[dict], tuple[str, str] | None]:
        now = time.monotonic()
        with self._lock:
            live = [
                dict(v)
                for v in self._items.values()
                if not v.get("exp") or now < v["exp"]
            ]
            return live, self._banner

    def _add(self, item: dict, item_id: str | None = None, ttl_s: float | None = 6.0, keep: bool = False) -> str:
        try:
            from memory.config_manager import get_pilot_config
            if not get_pilot_config().get("overlay_enabled", True):
                return ""
        except Exception:
            pass
        key = item_id or uuid.uuid4().hex[:8]
        item = dict(item)
        item["exp"] = None if keep or not ttl_s else (time.monotonic() + max(0.5, float(ttl_s)))
        with self._lock:
            self._items[key] = item
        self._emit_refresh()
        return key

    def box(self, x: int, y: int, w: int, h: int, label: str = "", color: str = "cyan",
            ttl_s: float = 6.0, keep: bool = False, item_id: str | None = None) -> str:
        return self._add({"kind": "box", "x": x, "y": y, "w": w, "h": h, "label": label, "color": color},
                         item_id=item_id, ttl_s=ttl_s, keep=keep)

    def circle(self, x: int, y: int, r: int = 28, label: str = "", color: str = "cyan",
               ttl_s: float = 6.0, keep: bool = False, item_id: str | None = None) -> str:
        return self._add({"kind": "circle", "x": x, "y": y, "r": r, "label": label, "color": color},
                         item_id=item_id, ttl_s=ttl_s, keep=keep)

    def arrow(self, x1: int, y1: int, x2: int, y2: int, label: str = "", color: str = "amber",
              ttl_s: float = 6.0, keep: bool = False, item_id: str | None = None) -> str:
        return self._add({"kind": "arrow", "x1": x1, "y1": y1, "x2": x2, "y2": y2, "label": label, "color": color},
                         item_id=item_id, ttl_s=ttl_s, keep=keep)

    def step(self, num: int, x: int, y: int, label: str = "", color: str = "emerald",
             ttl_s: float = 8.0, keep: bool = False, item_id: str | None = None) -> str:
        return self._add({"kind": "step", "num": int(num), "x": x, "y": y, "label": label, "color": color},
                         item_id=item_id, ttl_s=ttl_s, keep=keep)

    def card(self, x: int, y: int, text: str, color: str = "cyan",
             ttl_s: float = 8.0, keep: bool = False, item_id: str | None = None) -> str:
        return self._add({"kind": "card", "x": x, "y": y, "text": text, "color": color},
                         item_id=item_id, ttl_s=ttl_s, keep=keep)

    def elements(self, elements: list[Any], ttl_s: float = 8.0, max_marks: int = 60) -> int:
        """Render Set-of-Mark `#id` boxes over a list of `screenview.Element` items."""
        with self._lock:
            old = [k for k in self._items if k.startswith("som_")]
            for k in old:
                del self._items[k]
        count = 0
        for el in elements[:max_marks]:
            eid = getattr(el, "id", None)
            x = getattr(el, "x", None)
            y = getattr(el, "y", None)
            w = getattr(el, "w", None)
            h = getattr(el, "h", None)
            if None in (eid, x, y, w, h) or w <= 2 or h <= 2:
                continue
            self._add({"kind": "mark", "id": eid, "x": int(x), "y": int(y), "w": int(w), "h": int(h), "color": "cyan"},
                      item_id=f"som_{eid}", ttl_s=ttl_s, keep=False)
            count += 1
        return count

    def pilot_banner(self, text: str | None, mode: str = "drive") -> None:
        with self._lock:
            self._banner = (str(text), mode) if text else None
        self._emit_refresh()

    def clear(self, prefix: str | None = None) -> None:
        with self._lock:
            if prefix:
                for k in [k for k in self._items if k.startswith(prefix)]:
                    del self._items[k]
            else:
                self._items.clear()
                self._banner = None
        self._emit_refresh()


_SERVICE = _OverlayService()


def attach(parent_widget=None) -> bool:
    return _SERVICE.attach(parent_widget)


def box(*a, **kw) -> str:
    return _SERVICE.box(*a, **kw)


def circle(*a, **kw) -> str:
    return _SERVICE.circle(*a, **kw)


def arrow(*a, **kw) -> str:
    return _SERVICE.arrow(*a, **kw)


def step(*a, **kw) -> str:
    return _SERVICE.step(*a, **kw)


def card(*a, **kw) -> str:
    return _SERVICE.card(*a, **kw)


def elements(els, ttl_s: float = 8.0, max_marks: int = 60) -> int:
    return _SERVICE.elements(els, ttl_s=ttl_s, max_marks=max_marks)


def pilot_banner(text: str | None, mode: str = "drive") -> None:
    _SERVICE.pilot_banner(text, mode=mode)


def clear(prefix: str | None = None) -> None:
    _SERVICE.clear(prefix=prefix)
