"""
SHAVIS SI — Smart Notes Knowledge Deck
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
    QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton, QTextEdit, QVBoxLayout, QWidget,
)

from core.paths import ensure_migrated, plugin_data
from core.si_theme import (
    animate_window_fade_in, apply_window_branding, build_plugin_stylesheet, derive_palette,
)

ensure_migrated()
NOTES_FILE = plugin_data("notes_data.json")


class NotesHUD(QWidget):
    def __init__(self):
        super().__init__()
        self._pal = derive_palette()
        self.setObjectName("SiRoot")
        self.setWindowTitle("SHAVIS SI — Smart Notes Deck")
        self.resize(680, 580)
        self.setStyleSheet(build_plugin_stylesheet(self._pal))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        hdr = QLabel("📝  SHAVIS SI · KNOWLEDGE NOTES DECK")
        hdr.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {self._pal['WHITE']}; letter-spacing: 1px;")
        layout.addWidget(hdr)

        self.search_bar = QLineEdit()
        self.search_bar.setPlaceholderText("🔍 Search notes by keyword or tag...")
        self.search_bar.textChanged.connect(self.filter_notes)
        layout.addWidget(self.search_bar)

        card = QFrame()
        card.setObjectName("SiCard")
        split_layout = QHBoxLayout(card)
        split_layout.setContentsMargins(12, 12, 12, 12)
        split_layout.setSpacing(10)

        self.notes_list = QListWidget()
        self.notes_list.setFixedWidth(230)
        self.notes_list.itemClicked.connect(self.load_selected_note)
        split_layout.addWidget(self.notes_list)

        right_box = QVBoxLayout()
        right_box.setSpacing(8)
        self.tag_input = QLineEdit()
        self.tag_input.setPlaceholderText("Tag / Category (e.g. WORK, IDEA, CODE)")
        right_box.addWidget(self.tag_input)

        self.editor = QTextEdit()
        self.editor.setPlaceholderText("Write structured notes, ideas, or snippets...")
        right_box.addWidget(self.editor)
        split_layout.addLayout(right_box)
        layout.addWidget(card, 1)

        btn_row = QHBoxLayout()
        self.btn_new = QPushButton("✚ New Note")
        self.btn_new.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_new.clicked.connect(self.new_note)
        btn_row.addWidget(self.btn_new)

        self.btn_save = QPushButton("💾 Save Note")
        self.btn_save.setObjectName("SiPrimary")
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save.clicked.connect(self.save_note)
        btn_row.addWidget(self.btn_save)

        self.btn_delete = QPushButton("🗑 Delete")
        self.btn_delete.setObjectName("SiDanger")
        self.btn_delete.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_delete.clicked.connect(self.delete_note)
        btn_row.addWidget(self.btn_delete)
        layout.addLayout(btn_row)

        self.notes = []
        self.current_note_id = None
        self.load_notes_from_disk()
        apply_window_branding(self, QApplication.instance())
        animate_window_fade_in(self, 190)

    def load_notes_from_disk(self):
        if NOTES_FILE.exists():
            try:
                self.notes = json.loads(NOTES_FILE.read_text(encoding="utf-8"))
            except Exception:
                self.notes = []
        self.render_list(self.notes)

    def render_list(self, items):
        self.notes_list.clear()
        for n in reversed(items):
            title = f"[{n.get('tag', 'GEN')}] {n.get('content', '')[:26]}..."
            item = QListWidgetItem(title)
            item.setData(Qt.ItemDataRole.UserRole, n.get("id"))
            self.notes_list.addItem(item)

    def filter_notes(self, text):
        if not text.strip():
            self.render_list(self.notes)
            return
        q = text.lower()
        self.render_list([n for n in self.notes if q in n.get("content", "").lower() or q in n.get("tag", "").lower()])

    def load_selected_note(self, item):
        nid = item.data(Qt.ItemDataRole.UserRole)
        note = next((n for n in self.notes if n.get("id") == nid), None)
        if note:
            self.current_note_id = note.get("id")
            self.tag_input.setText(note.get("tag", ""))
            self.editor.setPlainText(note.get("content", ""))

    def new_note(self):
        self.current_note_id = None
        self.tag_input.clear()
        self.editor.clear()
        self.editor.setFocus()

    def save_note(self):
        content = self.editor.toPlainText().strip()
        if not content:
            return
        tag = self.tag_input.text().strip().upper() or "GENERAL"
        if self.current_note_id:
            for n in self.notes:
                if n.get("id") == self.current_note_id:
                    n["content"] = content
                    n["tag"] = tag
                    n["timestamp"] = time.strftime("%Y-%m-%d %H:%M:%S")
                    break
        else:
            new_id = int(time.time() * 1000)
            self.notes.append({
                "id": new_id,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "tag": tag,
                "content": content,
            })
            self.current_note_id = new_id
        try:
            NOTES_FILE.write_text(json.dumps(self.notes, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        self.render_list(self.notes)

    def delete_note(self):
        if not self.current_note_id:
            return
        self.notes = [n for n in self.notes if n.get("id") != self.current_note_id]
        try:
            NOTES_FILE.write_text(json.dumps(self.notes, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        self.new_note()
        self.render_list(self.notes)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    hud = NotesHUD()
    hud.show()
    sys.exit(app.exec())
