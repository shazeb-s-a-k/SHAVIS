"""
SHAVIS SI — Smart Clipboard Manager HUD
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton, QTextEdit, QVBoxLayout, QWidget,
)

from core.paths import ensure_migrated, plugin_data
from core.si_theme import (
    animate_window_fade_in, apply_window_branding, build_plugin_stylesheet, derive_palette,
)

ensure_migrated()
DATA_FILE = plugin_data("clipboard_history.json")


class ClipboardHUD(QWidget):
    def __init__(self):
        super().__init__()
        self._pal = derive_palette()
        self.setObjectName("SiRoot")
        self.setWindowTitle("SHAVIS SI — Smart Clipboard HUD")
        self.resize(560, 580)
        self.setStyleSheet(build_plugin_stylesheet(self._pal))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        hdr = QLabel("📋  SHAVIS SI · SMART CLIPBOARD HUD")
        hdr.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {self._pal['WHITE']}; letter-spacing: 1px;")
        layout.addWidget(hdr)

        self.search_bar = QLineEdit()
        self.search_bar.setPlaceholderText("🔍 Search clipboard history...")
        self.search_bar.textChanged.connect(self.filter_items)
        layout.addWidget(self.search_bar)

        card = QFrame()
        card.setObjectName("SiCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(10, 10, 10, 10)
        cl.setSpacing(8)
        self.list_widget = QListWidget()
        self.list_widget.itemClicked.connect(self.item_selected)
        cl.addWidget(self.list_widget, 1)

        self.preview_text = QTextEdit()
        self.preview_text.setFixedHeight(125)
        self.preview_text.setReadOnly(True)
        cl.addWidget(self.preview_text)
        layout.addWidget(card, 1)

        btn_layout = QHBoxLayout()
        self.btn_copy = QPushButton("⚡ Copy to Clipboard")
        self.btn_copy.setObjectName("SiPrimary")
        self.btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy.clicked.connect(self.copy_selected)
        btn_layout.addWidget(self.btn_copy)

        self.btn_clear = QPushButton("🗑 Clear All")
        self.btn_clear.setObjectName("SiDanger")
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.clicked.connect(self.clear_all)
        btn_layout.addWidget(self.btn_clear)
        layout.addLayout(btn_layout)

        self.history = []
        self.load_data()
        apply_window_branding(self, QApplication.instance())
        animate_window_fade_in(self, 190)

    def load_data(self):
        if DATA_FILE.exists():
            try:
                self.history = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            except Exception:
                self.history = []
        self.populate_list(self.history)

    def populate_list(self, items):
        self.list_widget.clear()
        for item in reversed(items):
            txt = f"[{item.get('timestamp', '')}] {item.get('preview', '')}"
            li = QListWidgetItem(txt)
            li.setData(Qt.ItemDataRole.UserRole, item.get("text", ""))
            self.list_widget.addItem(li)

    def filter_items(self, query):
        if not query.strip():
            self.populate_list(self.history)
            return
        q = query.lower()
        self.populate_list([x for x in self.history if q in x.get("text", "").lower()])

    def item_selected(self, item):
        self.preview_text.setPlainText(item.data(Qt.ItemDataRole.UserRole) or "")

    def copy_selected(self):
        cur = self.list_widget.currentItem()
        if cur:
            content = cur.data(Qt.ItemDataRole.UserRole)
            if content:
                QApplication.clipboard().setText(content)
                self.btn_copy.setText("✓ Copied!")

    def clear_all(self):
        if DATA_FILE.exists():
            try:
                DATA_FILE.unlink()
            except Exception:
                pass
        self.history = []
        self.populate_list([])
        self.preview_text.clear()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    hud = ClipboardHUD()
    hud.show()
    sys.exit(app.exec())
