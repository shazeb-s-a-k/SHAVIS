"""
Cyberpunk Floating Clipboard Manager HUD Window.
"""

import sys
import json
from pathlib import Path
from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QLineEdit, QListWidget, QListWidgetItem, QPushButton, QTextEdit
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QColor

DATA_FILE = Path(__file__).resolve().parent / "clipboard_history.json"

class ClipboardHUD(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SHAVIS — Smart Clipboard HUD")
        self.resize(520, 560)
        self.setStyleSheet("""
            QWidget {
                background-color: #010a10;
                color: #cceeff;
                font-family: 'Segoe UI', 'Courier New', sans-serif;
            }
            QLineEdit {
                background-color: #021420;
                border: 1px solid #00d4ff;
                border-radius: 4px;
                color: #00d4ff;
                padding: 6px;
                font-size: 13px;
            }
            QListWidget {
                background-color: #010f18;
                border: 1px solid #0d3347;
                border-radius: 4px;
                padding: 4px;
            }
            QListWidget::item {
                border-bottom: 1px solid #0d3347;
                padding: 8px;
                color: #8ab4f8;
            }
            QListWidget::item:selected {
                background-color: #002b40;
                color: #00d4ff;
                border: 1px solid #00d4ff;
                border-radius: 4px;
            }
            QPushButton {
                background-color: #021a29;
                color: #00d4ff;
                border: 1px solid #0f4060;
                border-radius: 4px;
                padding: 6px 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #003652;
                border-color: #00d4ff;
            }
            QTextEdit {
                background-color: #02111a;
                border: 1px solid #0d3347;
                border-radius: 4px;
                color: #ffffff;
                font-family: 'Courier New', monospace;
                font-size: 12px;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        # Header
        hdr = QLabel("📋 SMART CLIPBOARD HUD")
        hdr.setFont(QFont("Courier New", 12, QFont.Weight.Bold))
        hdr.setStyleSheet("color: #00d4ff; margin-bottom: 4px;")
        layout.addWidget(hdr)

        # Search Bar
        self.search_bar = QLineEdit()
        self.search_bar.setPlaceholderText("🔍 Search clipboard history...")
        self.search_bar.textChanged.connect(self.filter_items)
        layout.addWidget(self.search_bar)

        # List Widget
        self.list_widget = QListWidget()
        self.list_widget.itemClicked.connect(self.item_selected)
        layout.addWidget(self.list_widget)

        # Preview Area
        self.preview_text = QTextEdit()
        self.preview_text.setFixedHeight(120)
        self.preview_text.setReadOnly(True)
        layout.addWidget(self.preview_text)

        # Buttons
        btn_layout = QHBoxLayout()
        self.btn_copy = QPushButton("⚡ COPY TO CLIPBOARD")
        self.btn_copy.clicked.connect(self.copy_selected)
        btn_layout.addWidget(self.btn_copy)

        self.btn_clear = QPushButton("🗑 CLEAR ALL")
        self.btn_clear.clicked.connect(self.clear_all)
        btn_layout.addWidget(self.btn_clear)

        layout.addLayout(btn_layout)

        self.history = []
        self.load_data()

    def load_data(self):
        if DATA_FILE.exists():
            try:
                with open(DATA_FILE, "r", encoding="utf-8") as f:
                    self.history = json.load(f)
            except Exception:
                self.history = []
        self.populate_list(self.history)

    def populate_list(self, items):
        self.list_widget.clear()
        for idx, item in enumerate(reversed(items)):
            txt = f"[{item.get('timestamp', '')}] {item.get('preview', '')}"
            li = QListWidgetItem(txt)
            li.setData(Qt.ItemDataRole.UserRole, item.get("text", ""))
            self.list_widget.addItem(li)

    def filter_items(self, query):
        if not query.strip():
            self.populate_list(self.history)
            return
        q = query.lower()
        filtered = [x for x in self.history if q in x.get("text", "").lower()]
        self.populate_list(filtered)

    def item_selected(self, item):
        content = item.data(Qt.ItemDataRole.UserRole)
        self.preview_text.setPlainText(content or "")

    def copy_selected(self):
        cur = self.list_widget.currentItem()
        if cur:
            content = cur.data(Qt.ItemDataRole.UserRole)
            if content:
                QApplication.clipboard().setText(content)
                self.btn_copy.setText("✓ COPIED!")
                self.btn_copy.setStyleSheet("background-color: #00552b; color: #00ff88; border: 1px solid #00ff88;")

    def clear_all(self):
        if DATA_FILE.exists():
            try:
                DATA_FILE.unlink()
            except Exception:
                pass
        self.history = []
        self.populate_list([])
        self.preview_text.clear()

def main():
    app = QApplication(sys.argv)
    hud = ClipboardHUD()
    hud.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
