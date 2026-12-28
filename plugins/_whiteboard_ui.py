"""
plugins/_whiteboard_ui.py — SHAVIS SI Interactive Whiteboard Studio
"""
from __future__ import annotations

import json
import os
import sys
import time
import uuid
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QFrame, QGraphicsScene, QGraphicsView, QHBoxLayout,
    QLabel, QMainWindow, QPushButton, QVBoxLayout, QWidget,
)

from core.paths import ensure_migrated, plugin_data
from core.si_theme import (
    animate_window_fade_in, apply_window_branding, build_plugin_stylesheet, derive_palette,
)

ensure_migrated()
STATE_FILE = plugin_data("whiteboard_state.json")


class VerticalCanvas(QGraphicsView):
    def __init__(self, scene, pal: dict[str, str], parent=None):
        super().__init__(scene, parent)
        self._pal = pal
        self._show_grid = True
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setStyleSheet(f"""
            QGraphicsView {{
                background-color: {pal['BG']};
                border: 1px solid {pal['BORDER']};
                border-radius: 14px;
            }}
        """)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def drawBackground(self, painter: QPainter, rect: QRectF):
        super().drawBackground(painter, rect)
        if not self._show_grid:
            return
        dot_col = QColor(self._pal["PRI"])
        dot_col.setAlpha(42)
        painter.setPen(QPen(dot_col, 1.5))
        step = 32
        x0 = int(rect.left()) - (int(rect.left()) % step)
        y0 = int(rect.top()) - (int(rect.top()) % step)
        pts = []
        for x in range(x0, int(rect.right()) + step, step):
            for y in range(y0, int(rect.bottom()) + step, step):
                pts.append(QPointF(x, y))
        if pts:
            painter.drawPoints(pts)


class Whiteboard(QMainWindow):
    def __init__(self):
        super().__init__()
        self._pal = derive_palette()
        self.setWindowTitle("SHAVIS SI — Interactive Whiteboard Studio")
        self.resize(1480, 880)
        self.setStyleSheet(build_plugin_stylesheet(self._pal))

        screen = QApplication.primaryScreen()
        screen_width = screen.size().width() if screen else 1920
        if screen_width < 1000:
            screen_width = 1920

        self.scene = QGraphicsScene(0, 0, screen_width - 100, 15000)
        self.view = VerticalCanvas(self.scene, self._pal)

        self.drawing = False
        self.last_point = None
        self.current_color_hex = self._pal["PRI"]
        self.current_color = QColor(self.current_color_hex)
        self.current_width = 3
        self.eraser_mode = False
        self._stroke_groups: list[list] = []
        self._cur_stroke: list = []

        self.view.mousePressEvent = self._mouse_press
        self.view.mouseMoveEvent = self._mouse_move
        self.view.mouseReleaseEvent = self._mouse_release

        self.init_ui()
        apply_window_branding(self, QApplication.instance())
        animate_window_fade_in(self, 210)

        self.drawn_count = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll_state)
        self.timer.start(200)

        self._snap_timer = QTimer(self)
        self._snap_timer.setSingleShot(True)
        self._snap_timer.timeout.connect(self.save_snapshot)
        QTimer.singleShot(80, self.save_snapshot)

    def init_ui(self):
        p = self._pal
        cw = QWidget()
        cw.setObjectName("SiRoot")
        lay = QVBoxLayout(cw)
        lay.setContentsMargins(16, 14, 16, 16)
        lay.setSpacing(12)

        toolbar_card = QFrame()
        toolbar_card.setObjectName("SiHeader")
        t_lay = QHBoxLayout(toolbar_card)
        t_lay.setContentsMargins(16, 10, 16, 10)
        t_lay.setSpacing(8)

        badge = QLabel("◈ SI STUDIO")
        badge.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
        badge.setStyleSheet(
            f"color: {p['PRI']}; background: {p['PRI_GHO']}; border: 1px solid {p['PRI']}; "
            f"border-radius: 10px; padding: 3px 9px;"
        )
        t_lay.addWidget(badge)

        title = QLabel("INTERACTIVE WHITEBOARD")
        title.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {p['WHITE']}; letter-spacing: 1px;")
        t_lay.addWidget(title)
        t_lay.addStretch(1)

        # Color swatches
        self._color_btns: dict[str, QPushButton] = {}
        colors = [
            (p["PRI"], "Accent"),
            ("#10f0a0", "Emerald"),
            ("#ffd147", "Amber"),
            ("#ff4769", "Crimson"),
            ("#eef9ff", "White"),
        ]
        for hex_code, name in colors:
            btn = QPushButton()
            btn.setFixedSize(26, 26)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(name)
            btn.clicked.connect(lambda _=False, h=hex_code: self.set_pen_color(h))
            t_lay.addWidget(btn)
            self._color_btns[hex_code] = btn
        self._refresh_color_btns()

        t_lay.addSpacing(8)

        # Width pills
        self._width_btns: dict[int, QPushButton] = {}
        for label, width in [("Fine", 2), ("Med", 4), ("Bold", 8), ("Marker", 14)]:
            b = QPushButton(label)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, w=width: self.set_pen_width(w))
            t_lay.addWidget(b)
            self._width_btns[width] = b
        self._refresh_width_btns()

        t_lay.addSpacing(8)

        self.btn_eraser = QPushButton("◻ Eraser")
        self.btn_eraser.setCheckable(True)
        self.btn_eraser.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_eraser.clicked.connect(self.toggle_eraser)
        t_lay.addWidget(self.btn_eraser)

        self.btn_grid = QPushButton("# Grid")
        self.btn_grid.setCheckable(True)
        self.btn_grid.setChecked(True)
        self.btn_grid.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_grid.clicked.connect(self.toggle_grid)
        t_lay.addWidget(self.btn_grid)

        btn_undo = QPushButton("↩ Undo")
        btn_undo.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_undo.clicked.connect(self.undo_stroke)
        t_lay.addWidget(btn_undo)

        btn_sync = QPushButton("🧠 Sync to SHAVIS")
        btn_sync.setToolTip("Push current whiteboard drawing directly to SHAVIS HUD even while in background")
        btn_sync.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_sync.setStyleSheet(f"background: {p['PRI_GHO']}; color: {p['WHITE']}; border: 1px solid {p['PRI']};")
        btn_sync.clicked.connect(self.sync_to_shavis)
        t_lay.addWidget(btn_sync)

        btn_clear = QPushButton("🗑 Clear")
        btn_clear.setObjectName("SiDanger")
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.clicked.connect(self.clear_all)
        t_lay.addWidget(btn_clear)

        lay.addWidget(toolbar_card)
        lay.addWidget(self.view, 1)
        self.setCentralWidget(cw)
        self.view.ensureVisible(0, 0, 10, 10)

    def _refresh_color_btns(self):
        for hx, btn in self._color_btns.items():
            active = (not self.eraser_mode) and (hx.lower() == self.current_color_hex.lower())
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: {hx}; border-radius: 13px; padding: 0;
                    border: {'3px solid #ffffff' if active else '2px solid #091824'};
                }}
                QPushButton:hover {{ border: 2px solid #ffffff; }}
            """)

    def _refresh_width_btns(self):
        p = self._pal
        for w, btn in self._width_btns.items():
            on = (not self.eraser_mode) and (w == self.current_width)
            btn.setStyleSheet(
                f"background: {p['PRI_GHO'] if on else p['PANEL']}; "
                f"color: {p['WHITE'] if on else p['TEXT_MED']}; "
                f"border: 1px solid {p['PRI'] if on else p['BORDER']};"
            )

    def set_pen_color(self, hex_code: str):
        self.current_color_hex = hex_code
        self.current_color = QColor(hex_code)
        self.eraser_mode = False
        self.btn_eraser.setChecked(False)
        self._refresh_color_btns()
        self._refresh_width_btns()

    def set_pen_width(self, width: int):
        self.current_width = width
        self.eraser_mode = False
        self.btn_eraser.setChecked(False)
        self._refresh_color_btns()
        self._refresh_width_btns()

    def toggle_eraser(self):
        self.eraser_mode = self.btn_eraser.isChecked()
        self._refresh_color_btns()
        self._refresh_width_btns()

    def toggle_grid(self):
        self.view._show_grid = self.btn_grid.isChecked()
        self.view.viewport().update()

    def undo_stroke(self):
        if self._stroke_groups:
            grp = self._stroke_groups.pop()
            for it in grp:
                self.scene.removeItem(it)
            self.save_snapshot()

    def _mouse_press(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drawing = True
            self.last_point = self.view.mapToScene(event.pos())
            self._cur_stroke = []
        else:
            super(VerticalCanvas, self.view).mousePressEvent(event)

    def _mouse_move(self, event):
        if self.drawing and self.last_point:
            pos = self.view.mapToScene(event.pos())
            pen = QPen(QColor(self._pal["BG"]), self.current_width * 5) if self.eraser_mode else QPen(self.current_color, self.current_width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            it = self.scene.addLine(self.last_point.x(), self.last_point.y(), pos.x(), pos.y(), pen)
            self._cur_stroke.append(it)
            self.last_point = pos
            if not self._snap_timer.isActive():
                self._snap_timer.start(450)
        else:
            super(VerticalCanvas, self.view).mouseMoveEvent(event)

    def save_snapshot(self):
        rect = self.scene.itemsBoundingRect()
        if rect.isNull() or rect.width() == 0 or rect.height() == 0:
            rect = QRectF(0, 0, 1280, 760)
        else:
            pad = 70
            rect = rect.adjusted(-pad, -pad, pad, pad)
            if rect.width() < 800:
                dx = (800 - rect.width()) * 0.5
                rect = rect.adjusted(-dx, 0, dx, 0)
            if rect.height() < 500:
                dy = (500 - rect.height()) * 0.5
                rect = rect.adjusted(0, -dy, 0, dy)
        pixmap = QPixmap(int(rect.width()), int(rect.height()))
        pixmap.fill(QColor(self._pal["BG"]))
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.scene.render(painter, QRectF(0, 0, rect.width(), rect.height()), rect)
        painter.end()
        snap_path = STATE_FILE.with_name("whiteboard_snapshot.jpg")
        tmp_path = STATE_FILE.with_name("whiteboard_snapshot.tmp.jpg")
        pixmap.save(str(tmp_path), "JPG", 92)
        try:
            os.replace(tmp_path, snap_path)
        except Exception:
            pixmap.save(str(snap_path), "JPG", 92)

    def _mouse_release(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drawing = False
            if not self._cur_stroke and self.last_point is not None:
                pen = QPen(QColor(self._pal["BG"]), self.current_width * 5) if self.eraser_mode else QPen(self.current_color, self.current_width)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                it = self.scene.addLine(self.last_point.x(), self.last_point.y(), self.last_point.x() + 0.5, self.last_point.y() + 0.5, pen)
                self._cur_stroke.append(it)
            if self._cur_stroke:
                self._stroke_groups.append(self._cur_stroke)
                self._cur_stroke = []
            self.save_snapshot()
        else:
            super(VerticalCanvas, self.view).mouseReleaseEvent(event)

    def sync_to_shavis(self):
        self.save_snapshot()
        snap_path = STATE_FILE.with_name("whiteboard_snapshot.jpg")
        bridge_file = STATE_FILE.with_name("ui_bridge.json")
        payload = {
            "id": uuid.uuid4().hex[:10],
            "type": "whiteboard_sync",
            "path": str(snap_path),
            "ts": time.time(),
            "prompt": "Look at my whiteboard drawing and read/explain what I wrote.",
        }
        tmp = STATE_FILE.with_name("ui_bridge.tmp.json")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, bridge_file)
        self.statusBar().showMessage("Synced whiteboard snapshot directly to SHAVIS HUD!", 3500)

    def clear_all(self):
        self.scene.clear()
        self._stroke_groups.clear()
        self.drawn_count = 0
        if STATE_FILE.exists():
            STATE_FILE.write_text("[]", encoding="utf-8")
        self.save_snapshot()

    def poll_state(self):
        if not STATE_FILE.exists():
            return
        try:
            text = STATE_FILE.read_text(encoding="utf-8")
            if not text.strip():
                return
            data = json.loads(text)
            if len(data) < self.drawn_count:
                self.scene.clear()
                self._stroke_groups.clear()
                self.drawn_count = 0
                self.last_text_y = 50
            changed = len(data) > self.drawn_count
            for item in data[self.drawn_count:]:
                self.render_item(item)
            self.drawn_count = len(data)
            if changed:
                self.save_snapshot()
        except Exception:
            pass

    def render_item(self, item):
        pen = QPen(QColor(item.get("color", self._pal["PRI"])), 3)
        if item["type"] == "shape":
            s = item["shape"]
            if s == "rectangle":
                self.scene.addRect(item["x1"], item["y1"], item["x2"] - item["x1"], item["y2"] - item["y1"], pen)
            elif s == "circle":
                r = item["x2"]
                self.scene.addEllipse(item["x1"] - r, item["y1"] - r, r * 2, r * 2, pen)
            elif s == "line":
                self.scene.addLine(item["x1"], item["y1"], item["x2"], item["y2"], pen)
        elif item["type"] == "text":
            txt = self.scene.addText(item["text"], QFont("Consolas", item.get("size", 24), QFont.Weight.Bold))
            txt.setDefaultTextColor(QColor(item.get("color", self._pal["PRI"])))
            x = item.get("x", 50)
            y = max(item.get("y", 0), getattr(self, "last_text_y", 50))
            txt.setPos(x, y)
            self.last_text_y = y + txt.boundingRect().height() + 10


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    w = Whiteboard()
    w.show()
    sys.exit(app.exec())
