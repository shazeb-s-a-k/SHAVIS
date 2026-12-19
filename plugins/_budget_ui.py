"""
SHAVIS SI — Personal Budget & Expense HUD
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QPushButton, QVBoxLayout, QWidget,
)

from core.paths import ensure_migrated, plugin_data
from core.si_theme import (
    animate_window_fade_in, apply_window_branding, build_plugin_stylesheet, derive_palette,
)

ensure_migrated()
DATA_FILE = plugin_data("budget_data.json")


class BudgetHUD(QWidget):
    def __init__(self):
        super().__init__()
        self._pal = derive_palette()
        p = self._pal
        self.setObjectName("SiRoot")
        self.setWindowTitle("SHAVIS SI — Budget & Expense HUD")
        self.resize(480, 540)
        self.setWindowFlags(Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setStyleSheet(build_plugin_stylesheet(p))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        hdr = QLabel("💰  SHAVIS SI · BUDGET & EXPENSE HUD")
        hdr.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {p['WHITE']}; letter-spacing: 1px;")
        lay.addWidget(hdr)

        self.summary_lbl = QLabel("Income: 0.00 | Spent: 0.00 | Net: 0.00")
        self.summary_lbl.setFont(QFont("Consolas", 10, QFont.Weight.Bold))
        self.summary_lbl.setStyleSheet(
            f"color: {p['GREEN']}; background: rgba(16, 240, 160, 0.08); padding: 10px 12px; "
            f"border: 1px solid rgba(16, 240, 160, 0.35); border-radius: 10px;"
        )
        lay.addWidget(self.summary_lbl)

        row1 = QHBoxLayout()
        self.kind_box = QComboBox()
        self.kind_box.addItems(["expense", "income"])
        self.amt_in = QLineEdit()
        self.amt_in.setPlaceholderText("Amount")
        self.cat_box = QComboBox()
        self.cat_box.addItems(["Food", "Transport", "Shopping", "Bills", "Health", "Salary", "General"])
        row1.addWidget(self.kind_box)
        row1.addWidget(self.amt_in, stretch=1)
        row1.addWidget(self.cat_box)
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        self.note_in = QLineEdit()
        self.note_in.setPlaceholderText("Merchant or note...")
        self.note_in.returnPressed.connect(self.add_entry)
        btn_add = QPushButton("+ Log Entry")
        btn_add.setObjectName("SiPrimary")
        btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add.clicked.connect(self.add_entry)
        row2.addWidget(self.note_in, stretch=1)
        row2.addWidget(btn_add)
        lay.addLayout(row2)

        card = QFrame()
        card.setObjectName("SiCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(10, 10, 10, 10)
        self.list_w = QListWidget()
        cl.addWidget(self.list_w)
        lay.addWidget(card, stretch=1)

        btn_del = QPushButton("✕ Delete Selected")
        btn_del.setObjectName("SiDanger")
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.clicked.connect(self.del_entry)
        lay.addWidget(btn_del)

        self.refresh()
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

    def _save(self, rows: list[dict]) -> None:
        DATA_FILE.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")

    def refresh(self):
        rows = self._load()
        cur_m = time.strftime("%Y-%m")
        m_rows = [r for r in rows if r.get("month") == cur_m]
        spent = sum(float(r.get("amount", 0)) for r in m_rows if r.get("kind") == "expense")
        earned = sum(float(r.get("amount", 0)) for r in m_rows if r.get("kind") == "income")
        self.summary_lbl.setText(f"{cur_m}  ·  In: {earned:,.2f}  ·  Out: {spent:,.2f}  ·  Net: {earned - spent:,.2f}")
        self.list_w.clear()
        for r in rows[:80]:
            sign = "+" if r.get("kind") == "income" else "-"
            self.list_w.addItem(f"{r.get('date', '')[:10]}  {sign}{float(r.get('amount', 0)):,.2f}  [{r.get('category', '')}]  {r.get('note', '')}")

    def add_entry(self):
        try:
            val = float(self.amt_in.text().strip())
        except Exception:
            return
        if val <= 0:
            return
        rows = self._load()
        rows.insert(0, {
            "id": int(time.time() * 1000),
            "kind": self.kind_box.currentText(),
            "amount": round(val, 2),
            "category": self.cat_box.currentText(),
            "note": self.note_in.text().strip() or self.cat_box.currentText(),
            "month": time.strftime("%Y-%m"),
            "date": time.strftime("%Y-%m-%d %H:%M"),
        })
        self._save(rows)
        self.amt_in.clear()
        self.note_in.clear()
        self.refresh()

    def del_entry(self):
        idx = self.list_w.currentRow()
        rows = self._load()
        if 0 <= idx < len(rows):
            rows.pop(idx)
            self._save(rows)
            self.refresh()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    w = BudgetHUD()
    w.show()
    sys.exit(app.exec())
