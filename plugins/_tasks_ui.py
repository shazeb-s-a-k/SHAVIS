"""
SHAVIS SI — Mission Task Board HUD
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
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget,
)

from core.paths import ensure_migrated, plugin_data
from core.si_theme import (
    animate_window_fade_in, apply_window_branding, build_plugin_stylesheet, derive_palette,
)

ensure_migrated()
DATA_FILE = plugin_data("tasks_data.json")


class TaskBoardHUD(QWidget):
    def __init__(self):
        super().__init__()
        self._pal = derive_palette()
        self.setObjectName("SiRoot")
        self.setWindowTitle("SHAVIS SI — Mission Task Board")
        self.resize(480, 540)
        self.setWindowFlags(Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setStyleSheet(build_plugin_stylesheet(self._pal))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        hdr = QLabel("📋  SHAVIS SI · MISSION TASK BOARD")
        hdr.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {self._pal['WHITE']}; letter-spacing: 1px;")
        lay.addWidget(hdr)

        add_row = QHBoxLayout()
        self.prio_box = QComboBox()
        self.prio_box.addItems(["HIGH", "MED", "LOW"])
        self.prio_box.setCurrentText("MED")
        self.prio_box.setFixedWidth(78)
        add_row.addWidget(self.prio_box)

        self.inp = QLineEdit()
        self.inp.setPlaceholderText("New mission or action item...")
        self.inp.returnPressed.connect(self.add_task)
        add_row.addWidget(self.inp, stretch=1)

        btn_add = QPushButton("+ Add")
        btn_add.setObjectName("SiPrimary")
        btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add.clicked.connect(self.add_task)
        add_row.addWidget(btn_add)
        lay.addLayout(add_row)

        card = QFrame()
        card.setObjectName("SiCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(10, 10, 10, 10)
        self.list_w = QListWidget()
        self.list_w.itemDoubleClicked.connect(self.toggle_selected)
        cl.addWidget(self.list_w)
        lay.addWidget(card, stretch=1)

        foot = QHBoxLayout()
        btn_done = QPushButton("✓ Toggle Done")
        btn_done.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_done.clicked.connect(self.toggle_selected)
        foot.addWidget(btn_done)

        btn_del = QPushButton("✕ Delete")
        btn_del.setObjectName("SiDanger")
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.clicked.connect(self.delete_selected)
        foot.addWidget(btn_del)

        btn_clear = QPushButton("Clear Done")
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.clicked.connect(self.clear_done)
        foot.addWidget(btn_clear)
        lay.addLayout(foot)

        self._last_mtime = 0.0
        self.refresh()
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._poll)
        self._tmr.start(1500)
        apply_window_branding(self, QApplication.instance())
        animate_window_fade_in(self, 190)

    def _load(self) -> list[dict]:
        if not DATA_FILE.exists():
            return []
        try:
            d = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            return d if isinstance(d, list) else []
        except Exception:
            return []

    def _save(self, tasks: list[dict]) -> None:
        DATA_FILE.write_text(json.dumps(tasks, indent=2, ensure_ascii=False), encoding="utf-8")
        try:
            self._last_mtime = DATA_FILE.stat().st_mtime
        except Exception:
            pass

    def _poll(self):
        try:
            if DATA_FILE.exists():
                mt = DATA_FILE.stat().st_mtime
                if mt != self._last_mtime:
                    self.refresh()
        except Exception:
            pass

    def refresh(self):
        self.list_w.clear()
        tasks = self._load()
        try:
            if DATA_FILE.exists():
                self._last_mtime = DATA_FILE.stat().st_mtime
        except Exception:
            pass
        for t in tasks:
            mark = "✓" if t.get("done") else "○"
            prio = t.get("priority", "MED")
            item = QListWidgetItem(f"{mark} [{prio}] {t.get('title', '')}")
            if t.get("done"):
                item.setForeground(QColor(self._pal["TEXT_DIM"]))
                f = item.font()
                f.setStrikeOut(True)
                item.setFont(f)
            elif prio == "HIGH":
                item.setForeground(QColor(self._pal["RED"]))
            elif prio == "LOW":
                item.setForeground(QColor(self._pal["PRI"]))
            self.list_w.addItem(item)

    def add_task(self):
        title = self.inp.text().strip()
        if not title:
            return
        tasks = self._load()
        tasks.insert(0, {
            "id": int(time.time() * 1000),
            "title": title,
            "priority": self.prio_box.currentText(),
            "done": False,
            "created": time.strftime("%Y-%m-%d %H:%M"),
        })
        self._save(tasks)
        self.inp.clear()
        self.refresh()

    def toggle_selected(self):
        row = self.list_w.currentRow()
        tasks = self._load()
        if 0 <= row < len(tasks):
            tasks[row]["done"] = not bool(tasks[row].get("done"))
            self._save(tasks)
            self.refresh()

    def delete_selected(self):
        row = self.list_w.currentRow()
        tasks = self._load()
        if 0 <= row < len(tasks):
            tasks.pop(row)
            self._save(tasks)
            self.refresh()

    def clear_done(self):
        tasks = [t for t in self._load() if not t.get("done")]
        self._save(tasks)
        self.refresh()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    w = TaskBoardHUD()
    w.show()
    sys.exit(app.exec())
