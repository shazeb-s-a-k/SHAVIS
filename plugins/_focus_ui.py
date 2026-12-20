"""
SHAVIS SI — Neural Focus Sprint HUD
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from core.si_theme import (
    animate_window_fade_in, apply_window_branding, build_plugin_stylesheet, derive_palette,
)

from core.paths import ensure_migrated, plugin_data

ensure_migrated()
STATE_FILE = plugin_data("focus_state.json")


class FocusHUD(QWidget):
    def __init__(self):
        super().__init__()
        self._pal = derive_palette()
        self.setObjectName("SiRoot")
        self.setWindowTitle("SHAVIS SI — Focus Sprint")
        self.resize(340, 210)
        self.setWindowFlags(Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setStyleSheet(build_plugin_stylesheet(self._pal))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(8)

        card = QFrame()
        card.setObjectName("SiCard")
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(14, 12, 14, 12)
        c_lay.setSpacing(6)

        self.title_lbl = QLabel("◈ SI FOCUS SPRINT")
        self.title_lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.title_lbl.setStyleSheet(f"color: {self._pal['PRI']}; letter-spacing: 1px;")
        self.title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        c_lay.addWidget(self.title_lbl)

        self.timer_lbl = QLabel("25:00")
        self.timer_lbl.setFont(QFont("Consolas", 30, QFont.Weight.Bold))
        self.timer_lbl.setStyleSheet(f"color: {self._pal['WHITE']}; margin: 2px 0;")
        self.timer_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        c_lay.addWidget(self.timer_lbl)

        self.status_lbl = QLabel("LOCKED IN · DEEP WORK MODE")
        self.status_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.status_lbl.setStyleSheet(f"color: {self._pal['GREEN']};")
        self.status_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        c_lay.addWidget(self.status_lbl)

        btn_row = QHBoxLayout()
        self.btn_toggle = QPushButton("⏸ Pause")
        self.btn_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle.clicked.connect(self.toggle_timer)
        btn_row.addWidget(self.btn_toggle)

        self.btn_stop = QPushButton("⏹ End Sprint")
        self.btn_stop.setObjectName("SiDanger")
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.clicked.connect(self.stop_sprint)
        btn_row.addWidget(self.btn_stop)
        c_lay.addLayout(btn_row)
        lay.addWidget(card)

        self.paused = False
        self.qtimer = QTimer(self)
        self.qtimer.timeout.connect(self.update_display)
        self.qtimer.start(1000)
        self.update_display()
        apply_window_branding(self, QApplication.instance())
        animate_window_fade_in(self, 180)

    def load_state(self) -> dict:
        if STATE_FILE.exists():
            try:
                return json.loads(STATE_FILE.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"active": True, "start_time": time.time(), "duration_sec": 1500}

    def update_display(self):
        if self.paused:
            return
        state = self.load_state()
        if not state.get("active"):
            self.timer_lbl.setText("00:00")
            self.status_lbl.setText("SPRINT COMPLETE")
            self.status_lbl.setStyleSheet(f"color: {self._pal['ACC2']};")
            return
        elapsed = time.time() - state.get("start_time", time.time())
        rem = max(0, state.get("duration_sec", 1500) - elapsed)
        m, s = int(rem // 60), int(rem % 60)
        self.timer_lbl.setText(f"{m:02d}:{s:02d}")
        if rem <= 0:
            self.status_lbl.setText("SPRINT COMPLETED! WELL DONE.")
            self.status_lbl.setStyleSheet(f"color: {self._pal['GREEN']};")

    def toggle_timer(self):
        self.paused = not self.paused
        self.btn_toggle.setText("▶ Resume" if self.paused else "⏸ Pause")

    def stop_sprint(self):
        try:
            STATE_FILE.write_text(json.dumps({"active": False, "start_time": 0, "duration_sec": 1500}), encoding="utf-8")
        except Exception:
            pass
        self.close()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    hud = FocusHUD()
    hud.show()
    sys.exit(app.exec())
